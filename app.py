"""Public web entrypoint; private handwriting data is not served here."""
from fastapi import FastAPI
from fastapi.responses import HTMLResponse

app = FastAPI(title="InstaWriter", docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/", response_class=HTMLResponse)
async def home():
    return """<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>InstaWriter</title>
<style>
body { margin:0; background:#faf9f6; color:#202820; font-family:system-ui,sans-serif; }
main { max-width:680px; margin:15vh auto; padding:32px; }
h1 { font-size:clamp(38px,8vw,64px); letter-spacing:-2px; }
p { font-size:19px; line-height:1.6; }
.status { color:#53614f; font-size:15px; }
</style></head><body><main>
<p class="status">En preparación</p><h1>InstaWriter</h1>
<p>Tus palabras, con tu propia letra.</p>
<p>Estamos preparando el editor y la creación de documentos personalizados.</p>
</main></body></html>"""


@app.get("/api/health")
async def health():
    return {"status": "ok", "service": "instawriter"}
