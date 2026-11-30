"""Happy Eyeballs (RFC 8305, simplified) for every outgoing connection the app makes.

Python connects to a host's addresses one at a time and waits the full timeout on each. Where
IPv6 is captured but not routed, e.g. an app in a VPN split tunnel whose profile has only an IPv4
address but `AllowedIPs = ..., ::/0` (the common Proton + WireSock setup), every IPv6 attempt hangs
until its timeout. With 8 IPv6 addresses for huggingface.co, a model download sat at 0% for minutes.

Here the addresses are tried side by side, IPv6 and IPv4 interleaved, a new attempt starting every
250 ms (or right away when one fails), and the first connection wins; the rest are closed.
install() applies it to the standard library (urllib, http.client, httpx/httpcore) and to urllib3
(requests).
"""
import queue
import socket
import threading

STAGGER = 0.25
_DEFAULT = socket._GLOBAL_DEFAULT_TIMEOUT
_original = socket.create_connection


def _interleave(infos):
    """Alternate families, starting with the family the system listed first."""
    if not infos:
        return []
    first = infos[0][0]
    a = [i for i in infos if i[0] == first]
    b = [i for i in infos if i[0] != first]
    out = []
    while a or b:
        if a:
            out.append(a.pop(0))
        if b:
            out.append(b.pop(0))
    return out


def create_connection(address, timeout=_DEFAULT, source_address=None, *, all_errors=False, socket_options=None):
    host, port = address[0], address[1]
    if isinstance(host, str) and host.startswith("["):
        host = host.strip("[]")
    if not (timeout is None or isinstance(timeout, (int, float))):
        timeout = _DEFAULT   # urllib3 passes its own "default timeout" marker
    infos = _interleave(socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM))
    if not infos:
        raise OSError(f"no addresses for {host}")
    results = queue.Queue()

    def attempt(info):
        family, type_, proto, _, sockaddr = info
        sock = None
        try:
            sock = socket.socket(family, type_, proto)
            for opt in socket_options or ():
                sock.setsockopt(*opt)
            if timeout is not _DEFAULT:
                sock.settimeout(timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect(sockaddr)
            results.put((sock, None))
        except OSError as e:
            if sock is not None:
                sock.close()
            results.put((None, e))

    winner, errors, pending = None, [], 0
    for info in infos:
        threading.Thread(target=attempt, args=(info,), daemon=True, name="connect").start()
        pending += 1
        try:
            sock, err = results.get(timeout=STAGGER)
        except queue.Empty:
            continue
        pending -= 1
        if sock is not None:
            winner = sock
            break
        errors.append(err)
    while winner is None and pending:
        sock, err = results.get()
        pending -= 1
        if sock is not None:
            winner = sock
        else:
            errors.append(err)
    if pending:   # attempts still in flight: close them when they finish
        def drain(n):
            for _ in range(n):
                late, _ = results.get()
                if late is not None:
                    late.close()
        threading.Thread(target=drain, args=(pending,), daemon=True, name="connect-drain").start()
    if winner is None:
        if all_errors and errors:
            raise ExceptionGroup("create_connection failed", errors)
        raise errors[0] if errors else OSError(f"could not connect to {host}")
    winner.settimeout(None if timeout is _DEFAULT else timeout)
    return winner


def install():
    socket.create_connection = create_connection
    try:
        import urllib3.util.connection as u3
        u3.create_connection = create_connection
    except ImportError:
        pass
