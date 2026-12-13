<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>{{ $title ?? 'Yönetici girişi' }} · {{ config('app.name') }}</title>
@if (config('settings.favicon'))<link rel="icon" href="{{ Storage::url(config('settings.favicon')) }}">@endif
<style>
:root{--bg:#070b16;--panel:#0d1424;--line:#1e2a44;--text:#e6ebf5;--muted:#8a97b2;--acc:#22d3ee;--acc2:#6366f1;--err:#f87171}
*{box-sizing:border-box}html,body{margin:0;height:100%}
body{background:var(--bg);color:var(--text);font:15px/1.5 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;display:grid;grid-template-columns:minmax(0,1.1fr) minmax(380px,.9fr);min-height:100vh}
.art{position:relative;overflow:hidden;padding:48px;display:flex;flex-direction:column;justify-content:space-between;
  background:radial-gradient(1200px 600px at -10% 110%,rgba(99,102,241,.35),transparent 60%),radial-gradient(800px 500px at 110% -10%,rgba(34,211,238,.25),transparent 60%),#0a1020;border-right:1px solid var(--line)}
.art:before{content:"";position:absolute;inset:0;background-image:linear-gradient(rgba(255,255,255,.04) 1px,transparent 1px),linear-gradient(90deg,rgba(255,255,255,.04) 1px,transparent 1px);background-size:44px 44px;mask-image:radial-gradient(ellipse at center,#000 30%,transparent 75%)}
.art>*{position:relative}
.brand{display:flex;align-items:center;gap:12px;font-weight:700;letter-spacing:.02em}
.mark{width:40px;height:40px;border-radius:12px;display:grid;place-items:center;background:linear-gradient(135deg,var(--acc),var(--acc2));box-shadow:0 8px 30px rgba(34,211,238,.35)}
.art h1{font-size:44px;line-height:1.1;margin:0 0 16px;letter-spacing:-.02em}
.art h1 span{background:linear-gradient(90deg,var(--acc),#a5b4fc);-webkit-background-clip:text;background-clip:text;color:transparent}
.art p{color:var(--muted);max-width:460px;margin:0}
.feats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;max-width:560px}
.feat{border:1px solid var(--line);background:rgba(13,20,36,.6);backdrop-filter:blur(6px);border-radius:14px;padding:14px}
.feat b{display:block;font-size:13px}.feat small{color:var(--muted);font-size:12px}
.side{display:flex;align-items:center;justify-content:center;padding:40px 24px;background:var(--panel)}
.box{width:100%;max-width:380px}
.badge{display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:600;color:var(--acc);border:1px solid rgba(34,211,238,.3);background:rgba(34,211,238,.08);padding:4px 10px;border-radius:99px;margin-bottom:18px}
.box h2{margin:0 0 6px;font-size:26px}.box .sub{color:var(--muted);margin:0 0 28px}
label{display:block;font-size:13px;font-weight:600;margin:0 0 6px;color:#c7d0e3}
.f{margin-bottom:16px}
input[type=email],input[type=password]{width:100%;height:48px;border-radius:12px;border:1px solid var(--line);background:#0a1020;color:var(--text);padding:0 14px;font-size:15px;outline:none;transition:border .15s,box-shadow .15s}
input:focus{border-color:var(--acc);box-shadow:0 0 0 4px rgba(34,211,238,.15)}
.row{display:flex;align-items:center;justify-content:space-between;margin:4px 0 22px;font-size:13px;color:var(--muted)}
.row label{display:flex;align-items:center;gap:8px;margin:0;font-weight:500;color:var(--muted)}
.row a{color:var(--acc);text-decoration:none}
button{width:100%;height:50px;border:0;border-radius:12px;font-weight:700;font-size:15px;color:#04121a;cursor:pointer;background:linear-gradient(90deg,var(--acc),#818cf8);box-shadow:0 10px 30px rgba(99,102,241,.35);transition:transform .1s,filter .15s}
button:hover{filter:brightness(1.08)}button:active{transform:translateY(1px)}button[disabled]{opacity:.6}
.err{color:var(--err);font-size:13px;margin-top:6px}
.foot{margin-top:28px;font-size:12px;color:var(--muted);text-align:center}.foot a{color:var(--muted)}
@media (max-width:900px){body{grid-template-columns:1fr}.art{padding:28px 20px;min-height:auto;border-right:0;border-bottom:1px solid var(--line)}.art h1{font-size:28px}.feats,.art p{display:none}.side{padding:32px 16px 48px}}
</style>
@livewireStyles
</head>
<body>
<section class="art">
  <div class="brand"><span class="mark"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#04121a" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l8 4v5c0 5-3.5 8-8 9-4.5-1-8-4-8-9V7z"/><path d="M9 12l2 2 4-4"/></svg></span>{{ config('app.name') }} · Yönetim</div>
  <div>
    <h1>Yönetim<br><span>merkezine</span> hoş geldin.</h1>
    <p>Siparişler, faturalar, havale onayları, ürünler ve site sayfaları tek yerden.</p>
  </div>
  <div class="feats">
    <div class="feat"><b>Faturalar</b><small>Havale/EFT onayı</small></div>
    <div class="feat"><b>Hizmetler</b><small>Hostpanel otomatik</small></div>
    <div class="feat"><b>Site</b><small>Blok düzenleyici</small></div>
  </div>
</section>
<main class="side">{{ $slot }}</main>
@livewireScripts
</body>
</html>
