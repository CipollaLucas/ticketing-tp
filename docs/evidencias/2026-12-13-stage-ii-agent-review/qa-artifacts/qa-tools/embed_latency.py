import json, time, urllib.request, sys
base = "http://h5-ollama:11434/v1/embeddings"
texts = [f"title: none | text: Evento de prueba número {i} con música en vivo, teatro y comedia en Buenos Aires" for i in range(64)]
for n in [int(x) for x in sys.argv[1:]]:
    body = json.dumps({"model": "embeddinggemma:300m", "input": texts[:n]}).encode()
    t = time.time()
    req = urllib.request.Request(base, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        d = json.load(r)
    print(f"batch={n} seconds={time.time()-t:.2f} vectors={len(d['data'])} dims={len(d['data'][0]['embedding'])}", flush=True)
