"""Güvenlik duvarı sayfası. Kurallar root tarafındaki helper/hp_firewall.py'de doğrulanır ve uygulanır."""
from fastapi import APIRouter, Form, Request

from core import act, call, ip_of, need, render

router = APIRouter()
DEST = "/firewall"


@router.get("/firewall")
def page(request: Request):
    u = need(request)
    err = ""
    try:
        fw = call("fw_status")
    except (RuntimeError, OSError) as e:
        fw, err = None, str(e)
    return render(request, "firewall.html", u, fw=fw, my_ip=ip_of(request), err=err or request.query_params.get("err", ""))


@router.post("/firewall/mode")
def mode(request: Request, csrf: str = Form(""), mode: str = Form(""), level: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "fw_set", f"{mode} {level}", "Koruma ayarı uygulandı", DEST, mode=mode, level=level)


@router.post("/firewall/list")
def change_list(request: Request, csrf: str = Form(""), which: str = Form(""), op: str = Form(""), net: str = Form(""),
                note: str = Form(""), hours: str = Form("0")):
    u = need(request, csrf)
    ok = {"allowadd": "İzin listesine eklendi", "allowdel": "İzin listesinden çıkarıldı",
          "denyadd": "Adres engellendi", "denydel": "Engel kaldırıldı"}.get(which + op, "Kaydedildi")
    return act(request, u, "fw_list", f"{which} {op} {net}", ok, DEST, list=which, op=op, net=net, note=note,
               hours=int(hours) if hours.isdigit() else 0, client=ip_of(request))


@router.post("/firewall/site")
def site(request: Request, csrf: str = Form(""), domain: str = Form(""), hours: str = Form("1")):
    u = need(request, csrf)
    n = int(hours) if hours.isdigit() else 1
    return act(request, u, "fw_site", f"{domain} {n}", "Site doğrulamaya alındı" if n else "Doğrulama kaldırıldı", DEST,
               domain=domain, hours=n)


@router.post("/firewall/port")
def port(request: Request, csrf: str = Form(""), op: str = Form(""), port: str = Form(""), proto: str = Form("tcp"),
         src: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "fw_port", f"{op} {port}/{proto} {src}", "Port açıldı" if op == "open" else "Port kapatıldı", DEST,
               op=op, port=port.strip(), proto=proto, src=src)
