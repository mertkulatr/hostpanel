"""Panelin bütün adreslerini JSON olarak yazar (t_accounts.py yetki taraması için). Boş, geçici veritabanıyla yüklenir."""
import inspect
import json
import sys

sys.path.insert(0, sys.argv[1])
from fastapi.routing import APIRoute  # noqa: E402
from main import app  # noqa: E402


def walk():
    import main
    for m in vars(main).values():
        if hasattr(m, "router") and m is not main and hasattr(m, "__file__"):
            yield from (r for r in m.router.routes if isinstance(r, APIRoute))
    yield from (r for r in app.router.routes if isinstance(r, APIRoute))


out = []
for r in walk():
    dep = r.dependant
    need = lambda ps: [(p.alias, "file" if "UploadFile" in str(getattr(p, "field_info", p).annotation) else "text") for p in ps  # noqa: E731
                       if (p.required if isinstance(getattr(p, "required", None), bool) else p.field_info.is_required())]
    for m in sorted(r.methods - {"HEAD"}):
        out.append({"m": m, "path": r.path, "q": need(dep.query_params), "b": need(dep.body_params), "src": inspect.getsource(r.endpoint)})
print(json.dumps(out))
