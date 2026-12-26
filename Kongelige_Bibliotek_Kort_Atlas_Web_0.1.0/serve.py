"""Start the local static prototype. No installation or database required."""
from pathlib import Path
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from functools import partial
import threading
import webbrowser

root=Path(__file__).resolve().parent
handler=partial(SimpleHTTPRequestHandler,directory=str(root))
with ThreadingHTTPServer(("127.0.0.1",0),handler) as server:
    url=f"http://127.0.0.1:{server.server_port}/"
    print("Kongelige Bibliotek - Kort & Atlas",flush=True)
    print(url,flush=True)
    print("Luk vinduet eller tryk Ctrl+C for at stoppe.",flush=True)
    threading.Timer(0.25,lambda:webbrowser.open(url)).start()
    try:server.serve_forever()
    except KeyboardInterrupt:pass
