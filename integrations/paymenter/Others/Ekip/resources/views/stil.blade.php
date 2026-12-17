{{-- Ekip çalışma alanı stilleri: yönetim temasının Tailwind derlemesi eklenti görünümlerini kapsamadığı için ayrı tanımlanır. --}}
<style>
:root{--ek-bg:#fff;--ek-bg2:var(--gray-50);--ek-bg3:var(--gray-100);--ek-line:var(--gray-200);--ek-text:var(--gray-950);--ek-muted:var(--gray-500);--ek-pri:var(--primary-600);--ek-pri-soft:color-mix(in oklab,var(--primary-500) 12%,transparent);--ek-me:var(--primary-600);--ek-me-text:#fff;--ek-danger:var(--danger-600);--ek-warn:var(--warning-600);--ek-ok:var(--success-600);--ek-r:12px}
.dark{--ek-bg:var(--gray-900);--ek-bg2:color-mix(in oklab,var(--gray-950) 60%,var(--gray-900));--ek-bg3:var(--gray-800);--ek-line:color-mix(in oklab,#fff 10%,transparent);--ek-text:var(--gray-100);--ek-muted:var(--gray-400);--ek-pri:var(--primary-400);--ek-me:var(--primary-600)}
.ek *{box-sizing:border-box}
.ek-i{width:1em;height:1em;display:inline-block;vertical-align:-.14em;flex:none;fill:currentColor}
.ek-ib .ek-i,.ek-send .ek-i,.ek-tools .ek-i{vertical-align:0}
.ek{color:var(--ek-text);font-size:14px;line-height:1.45}
.ek a{color:inherit}
.ek-link{color:var(--ek-pri)!important;text-decoration:none;font-weight:500}.ek-link:hover{text-decoration:underline}
.ek-muted{color:var(--ek-muted)}.ek-small{font-size:12px}.ek-xs{font-size:11px}.ek-b{font-weight:600}
.ek-card{background:var(--ek-bg);border:1px solid var(--ek-line);border-radius:var(--ek-r)}
.ek-row{display:flex;align-items:center;gap:8px}.ek-col{display:flex;flex-direction:column;gap:8px}.ek-grow{flex:1;min-width:0}.ek-wrap{flex-wrap:wrap}
.ek-trunc{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ek-av{--h:210;width:36px;height:36px;border-radius:50%;flex:none;display:inline-flex;align-items:center;justify-content:center;font-weight:600;font-size:13px;color:hsl(var(--h) 55% 30%);background:hsl(var(--h) 70% 88%);position:relative;letter-spacing:.02em}
.dark .ek-av{color:hsl(var(--h) 70% 85%);background:hsl(var(--h) 35% 28%)}
.ek-av.sm{width:26px;height:26px;font-size:10px}.ek-av.lg{width:48px;height:48px;font-size:16px}
.ek-av.grp{border-radius:10px}
.ek-av .on{position:absolute;right:-1px;bottom:-1px;width:11px;height:11px;border-radius:50%;background:var(--ek-ok);border:2px solid var(--ek-bg)}
.ek-badge{display:inline-flex;align-items:center;gap:4px;padding:1px 8px;border-radius:999px;font-size:11px;font-weight:600;background:var(--ek-bg3);color:var(--ek-muted);white-space:nowrap}
.ek-badge.pri{background:var(--ek-pri-soft);color:var(--ek-pri)}
.ek-badge.danger{background:color-mix(in oklab,var(--danger-500) 14%,transparent);color:var(--ek-danger)}
.ek-badge.warning{background:color-mix(in oklab,var(--warning-500) 16%,transparent);color:var(--ek-warn)}
.ek-badge.success{background:color-mix(in oklab,var(--success-500) 14%,transparent);color:var(--ek-ok)}
.ek-badge.info{background:color-mix(in oklab,var(--info-500) 14%,transparent);color:var(--info-600)}
.ek-count{min-width:20px;height:20px;padding:0 6px;border-radius:999px;background:var(--ek-danger);color:#fff;font-size:11px;font-weight:700;display:inline-flex;align-items:center;justify-content:center}
.ek-btn{display:inline-flex;align-items:center;justify-content:center;gap:6px;height:36px;padding:0 14px;border-radius:9px;border:1px solid var(--ek-line);background:var(--ek-bg);color:var(--ek-text);font-weight:600;font-size:13px;cursor:pointer;transition:background .15s,border-color .15s;white-space:nowrap}
.ek-btn:hover{background:var(--ek-bg3)}
.ek-btn.pri{background:var(--primary-600);border-color:var(--primary-600);color:#fff}.ek-btn.pri:hover{background:var(--primary-500)}
.ek-btn.danger{color:var(--ek-danger)}
.ek-btn:disabled{opacity:.55;cursor:default}
.ek-btn.sm{height:30px;padding:0 10px;font-size:12px}
.ek-ib{width:34px;height:34px;border-radius:9px;display:inline-flex;align-items:center;justify-content:center;color:var(--ek-muted);background:transparent;border:0;cursor:pointer;font-size:18px;flex:none}
.ek-ib:hover{background:var(--ek-bg3);color:var(--ek-text)}.ek-ib.on{color:var(--ek-pri)}
.ek-input,.ek-textarea,.ek-select{width:100%;border:1px solid var(--ek-line);background:var(--ek-bg);color:var(--ek-text);border-radius:9px;padding:8px 11px;font-size:14px;outline:none}
.ek-input:focus,.ek-textarea:focus,.ek-select:focus{border-color:var(--primary-500);box-shadow:0 0 0 3px var(--ek-pri-soft)}
.ek-textarea{resize:none;line-height:1.45}
.ek-label{font-size:13px;font-weight:600;margin-bottom:4px;display:block}
.ek-err{color:var(--ek-danger);font-size:12px;margin-top:4px}
.ek-check{display:flex;align-items:center;gap:10px;padding:7px 8px;border-radius:9px;cursor:pointer}.ek-check:hover{background:var(--ek-bg3)}
.ek-check input{width:16px;height:16px;accent-color:var(--primary-600)}
.ek-empty{padding:40px 20px;text-align:center;color:var(--ek-muted)}
.ek-empty>.ek-i{font-size:40px;display:block;margin:0 auto 8px;opacity:.6}
.ek-text a{color:var(--ek-pri);text-decoration:underline;word-break:break-all}
.ek-text{word-wrap:break-word;overflow-wrap:anywhere;white-space:normal}

/* ---- Mesajlar ---- */
.ek-chat{display:grid;grid-template-columns:320px 1fr;height:calc(100dvh - 4rem - 48px);min-height:480px;overflow:hidden}
.ek-chat.has-info{grid-template-columns:320px 1fr 270px}
.ek-side{border-right:1px solid var(--ek-line);display:flex;flex-direction:column;min-height:0;background:var(--ek-bg)}
.ek-side-h{padding:14px 14px 10px;display:flex;flex-direction:column;gap:10px;border-bottom:1px solid var(--ek-line)}
.ek-list{overflow-y:auto;flex:1;padding:6px}
.ek-conv{display:flex;align-items:center;gap:10px;padding:9px 10px;border-radius:10px;cursor:pointer;width:100%;text-align:left;background:none;border:0;color:inherit}
.ek-conv:hover{background:var(--ek-bg3)}.ek-conv.act{background:var(--ek-pri-soft)}
.ek-conv .ad{font-weight:600;font-size:14px}.ek-conv.unread .ad{font-weight:700}
.ek-conv .alt{font-size:12.5px;color:var(--ek-muted)}.ek-conv.unread .alt{color:var(--ek-text)}
.ek-main{display:flex;flex-direction:column;min-width:0;min-height:0;background:var(--ek-bg2)}
.ek-main-h{height:62px;flex:none;padding:0 14px;display:flex;align-items:center;gap:10px;border-bottom:1px solid var(--ek-line);background:var(--ek-bg)}
.ek-msgs{flex:1;overflow-y:auto;padding:16px 18px 8px;display:flex;flex-direction:column;gap:2px;position:relative}
.ek-day{align-self:center;margin:12px 0 8px;font-size:11.5px;font-weight:600;color:var(--ek-muted);background:var(--ek-bg);border:1px solid var(--ek-line);padding:2px 12px;border-radius:999px}
.ek-sys{align-self:center;font-size:12px;color:var(--ek-muted);margin:6px 0;text-align:center;max-width:80%}
.ek-m{display:flex;gap:8px;align-items:flex-end;max-width:78%;position:relative}
.ek-m.me{align-self:flex-end;flex-direction:row-reverse}
.ek-m.cont{margin-top:-1px}.ek-m.first{margin-top:8px}
.ek-m .ek-av{align-self:flex-end}.ek-m .ek-av.hide{visibility:hidden}
.ek-bub{background:var(--ek-bg);border:1px solid var(--ek-line);border-radius:14px;padding:7px 11px 6px;min-width:60px;max-width:100%;position:relative}
.ek-m.me .ek-bub{background:var(--ek-me);border-color:transparent;color:var(--ek-me-text)}
.ek-m.me .ek-bub .ek-text a{color:#fff}
.ek-m.hl .ek-bub{box-shadow:0 0 0 3px color-mix(in oklab,var(--warning-500) 55%,transparent)}
.ek-bub .who{font-size:12px;font-weight:700;margin-bottom:2px}
.ek-bub .meta{font-size:10.5px;opacity:.7;text-align:right;margin-top:2px;white-space:nowrap}
.ek-bub.del{font-style:italic;opacity:.65}
.ek-quote{display:flex;gap:8px;align-items:center;border-left:3px solid var(--primary-500);background:color-mix(in oklab,var(--ek-bg3) 80%,transparent);border-radius:6px;padding:4px 8px;margin:2px 0 5px;font-size:12.5px;cursor:pointer;max-width:420px}
.ek-m.me .ek-quote{background:rgba(255,255,255,.16);border-left-color:#fff}
.ek-quote img{width:36px;height:36px;object-fit:cover;border-radius:4px;flex:none}
.ek-imgs{display:grid;gap:4px;margin:3px 0;grid-template-columns:repeat(2,minmax(0,160px))}
.ek-imgs.one{grid-template-columns:minmax(0,300px)}
.ek-imgs img{width:100%;height:100%;max-height:300px;object-fit:cover;border-radius:9px;cursor:zoom-in;display:block;background:var(--ek-bg3)}
.ek-imgs.multi img{aspect-ratio:1}
.ek-file{display:flex;align-items:center;gap:10px;padding:7px 10px;border-radius:9px;background:var(--ek-bg3);margin:3px 0;text-decoration:none;max-width:320px}
.ek-m.me .ek-file{background:rgba(255,255,255,.16)}
.ek-file .ext{width:36px;height:36px;border-radius:7px;background:var(--primary-600);color:#fff;font-size:10px;font-weight:700;display:flex;align-items:center;justify-content:center;flex:none}
.ek-m.me .ek-file .ext{background:#fff;color:var(--primary-700)}
.ek-reacts{display:flex;gap:4px;flex-wrap:wrap;margin-top:3px}
.ek-m.me .ek-reacts{justify-content:flex-end}
.ek-react{display:inline-flex;align-items:center;gap:3px;padding:1px 7px;border-radius:999px;border:1px solid var(--ek-line);background:var(--ek-bg);font-size:12.5px;cursor:pointer;color:var(--ek-text)}
.ek-react.ben{border-color:var(--primary-500);background:var(--ek-pri-soft)}
.ek-tools{position:absolute;top:-22px;display:flex;visibility:hidden;opacity:0;transition:opacity .12s,visibility 0s linear .3s;gap:2px;background:var(--ek-bg);border:1px solid var(--ek-line);border-radius:999px;padding:2px 4px;box-shadow:0 4px 14px rgba(0,0,0,.08);z-index:5}
.ek-m:not(.me) .ek-tools{left:36px}.ek-m.me .ek-tools{right:0}
.ek-m:hover .ek-tools,.ek-tools:focus-within{visibility:visible;opacity:1;transition-delay:0s}
.ek-tools::after{content:'';position:absolute;left:0;right:0;bottom:-12px;height:12px}
.ek-tools button{border:0;background:none;cursor:pointer;width:28px;height:28px;border-radius:50%;font-size:15px;display:inline-flex;align-items:center;justify-content:center;color:var(--ek-muted)}
.ek-tools button:hover{background:var(--ek-bg3);color:var(--ek-text)}
.ek-compose{border-top:1px solid var(--ek-line);background:var(--ek-bg);padding:10px 14px 12px;flex:none}
.ek-compose-box{display:flex;align-items:flex-end;gap:6px;border:1px solid var(--ek-line);border-radius:14px;padding:5px 6px 5px 8px;background:var(--ek-bg)}
.ek-compose-box:focus-within{border-color:var(--primary-500);box-shadow:0 0 0 3px var(--ek-pri-soft)}
.ek-compose textarea{flex:1;border:0;outline:none;resize:none;background:transparent;color:var(--ek-text);font-size:14px;max-height:160px;min-height:24px;padding:6px 2px;line-height:1.45;box-shadow:none}
.ek-compose textarea:focus{box-shadow:none;outline:none}
.ek-send{width:36px;height:36px;border-radius:10px;border:0;background:var(--primary-600);color:#fff;font-size:17px;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;flex:none}
.ek-send:disabled{opacity:.5;cursor:default}
.ek-replybar{display:flex;align-items:center;gap:10px;padding:6px 10px;margin-bottom:8px;border-left:3px solid var(--primary-500);background:var(--ek-bg3);border-radius:8px;font-size:12.5px}
.ek-thumbs{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px}
.ek-thumb{position:relative;width:64px;height:64px;border-radius:9px;border:1px solid var(--ek-line);background:var(--ek-bg3);display:flex;align-items:center;justify-content:center;overflow:hidden;font-size:10px;font-weight:700;color:var(--ek-muted);text-align:center;padding:2px}
.ek-thumb img{width:100%;height:100%;object-fit:cover;position:absolute;inset:0}
.ek-thumb button{position:absolute;top:2px;right:2px;width:18px;height:18px;border-radius:50%;border:0;background:rgba(0,0,0,.6);color:#fff;font-size:11px;cursor:pointer;display:flex;align-items:center;justify-content:center;z-index:2}
.ek-drop{position:absolute;inset:0;background:color-mix(in oklab,var(--primary-500) 14%,transparent);border:2px dashed var(--primary-500);border-radius:12px;display:flex;align-items:center;justify-content:center;font-weight:700;color:var(--ek-pri);z-index:20;pointer-events:none}
.ek-info{border-left:1px solid var(--ek-line);background:var(--ek-bg);overflow-y:auto;padding:16px}
.ek-lightbox{position:fixed;inset:0;background:rgba(0,0,0,.85);z-index:100;display:flex;align-items:center;justify-content:center;padding:24px}
.ek-lightbox img{max-width:100%;max-height:100%;border-radius:8px}
.ek-lightbox .x{position:absolute;top:14px;right:18px;color:#fff;font-size:28px;background:none;border:0;cursor:pointer}
.ek-lightbox .dl{position:absolute;top:18px;right:64px;color:#fff;font-size:22px}
.ek-back{display:none}
@media (max-width:1100px){.ek-chat.has-info{grid-template-columns:300px 1fr}.ek-info{display:none}}
@media (max-width:760px){
 .ek-chat,.ek-chat.has-info{grid-template-columns:1fr;height:calc(100dvh - 4rem - 24px)}
 .ek-chat.open .ek-side{display:none}.ek-chat:not(.open) .ek-main{display:none}
 .ek-back{display:inline-flex}.ek-m{max-width:92%}.ek-tools{top:-30px}
 .ek-m:not(.me) .ek-tools{right:auto;left:30px;transform:none}.ek-m.me .ek-tools{left:auto;right:0;transform:none}
}

/* ---- Akış ---- */
.ek-feed{display:grid;grid-template-columns:minmax(0,1fr) 300px;gap:20px;align-items:start}
@media (max-width:1000px){.ek-feed{grid-template-columns:1fr}}
.ek-post{padding:16px 18px}
.ek-post.pin{border-color:color-mix(in oklab,var(--warning-500) 45%,transparent)}
.ek-post.imp{border-left:4px solid var(--ek-danger)}
.ek-post h3{font-size:16px;font-weight:700;margin:10px 0 4px}
.ek-actions{display:flex;gap:4px;border-top:1px solid var(--ek-line);margin-top:12px;padding-top:8px;flex-wrap:wrap}
.ek-act{display:inline-flex;align-items:center;gap:6px;padding:6px 10px;border-radius:8px;border:0;background:none;color:var(--ek-muted);font-weight:600;font-size:13px;cursor:pointer}
.ek-act:hover{background:var(--ek-bg3);color:var(--ek-text)}.ek-act.on{color:var(--ek-pri)}
.ek-cmt{display:flex;gap:8px;margin-top:10px}
.ek-cmt .b{background:var(--ek-bg3);border-radius:12px;padding:6px 11px;max-width:100%}
.ek-chips{display:flex;gap:6px;flex-wrap:wrap}
.ek-chip{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:999px;border:1px solid var(--ek-line);background:var(--ek-bg);cursor:pointer;font-size:12.5px;font-weight:600;color:var(--ek-text)}
.ek-chip.on{background:var(--ek-pri-soft);border-color:var(--primary-500);color:var(--ek-pri)}
.ek-section-t{font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:var(--ek-muted);margin-bottom:8px}
.ek-gal{display:grid;gap:6px;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));margin-top:10px}
.ek-gal img{width:100%;aspect-ratio:4/3;object-fit:cover;border-radius:10px;cursor:zoom-in;display:block;background:var(--ek-bg3)}
.ek-gal.one{grid-template-columns:minmax(0,520px)}.ek-gal.one img{aspect-ratio:auto;max-height:420px}

/* ---- Şirket yapısı ---- */
.ek-org{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:16px}
.ek-dep{padding:0;overflow:hidden}
.ek-dep-h{padding:14px 16px;border-bottom:1px solid var(--ek-line);display:flex;align-items:center;gap:10px}
.ek-dep-h .bar{width:6px;align-self:stretch;border-radius:4px;background:var(--primary-500)}
.ek-person{display:flex;align-items:center;gap:10px;padding:8px 16px}
.ek-person:hover{background:var(--ek-bg2)}
.ek-sub{padding:8px 16px 12px;border-top:1px dashed var(--ek-line)}

/* ---- Zil ---- */
.ek-bell{position:relative}
.ek-bell .dot{position:absolute;top:2px;right:0;min-width:17px;height:17px;padding:0 4px;border-radius:999px;background:var(--ek-danger);color:#fff;font-size:10px;font-weight:700;display:flex;align-items:center;justify-content:center;border:2px solid var(--ek-bg)}
.ek-pop{position:absolute;right:0;top:44px;width:380px;max-width:calc(100vw - 24px);z-index:60;box-shadow:0 18px 40px rgba(0,0,0,.14);overflow:hidden}
.ek-pop-h{display:flex;align-items:center;gap:8px;padding:12px 14px;border-bottom:1px solid var(--ek-line)}
.ek-nlist{max-height:420px;overflow-y:auto}
.ek-n{display:flex;gap:10px;padding:10px 14px;text-decoration:none;border-bottom:1px solid var(--ek-line);cursor:pointer}
.ek-n:hover{background:var(--ek-bg2)}.ek-n.new{background:var(--ek-pri-soft)}
.ek-n .ic{width:32px;height:32px;border-radius:50%;background:var(--ek-bg3);display:flex;align-items:center;justify-content:center;font-size:16px;color:var(--ek-pri);flex:none}
.ek-set{padding:10px 14px;border-top:1px solid var(--ek-line);background:var(--ek-bg2);display:flex;flex-direction:column;gap:6px}
.ek-sw{display:flex;align-items:center;justify-content:space-between;gap:10px;font-size:13px;cursor:pointer}
.ek-sw input{appearance:none;width:34px;height:20px;border-radius:999px;background:var(--gray-300);position:relative;cursor:pointer;transition:background .15s;flex:none}
.dark .ek-sw input{background:var(--gray-600)}
.ek-sw input::after{content:'';position:absolute;top:2px;left:2px;width:16px;height:16px;border-radius:50%;background:#fff;transition:left .15s}
.ek-sw input:checked{background:var(--primary-600)}.ek-sw input:checked::after{left:16px}

/* ---- Talepler / notlar ---- */
.ek-tl{display:flex;flex-direction:column;gap:12px}
.ek-tm{display:flex;gap:10px}
.ek-tm .b{flex:1;min-width:0;padding:10px 14px}
.ek-tm.sys{align-items:center;color:var(--ek-muted);font-size:12.5px;gap:8px;padding-left:8px}
.ek-tm.sys .ek-i{font-size:15px}
.ek-grid2{display:grid;grid-template-columns:minmax(0,1fr) 320px;gap:20px;align-items:start}
@media (max-width:1000px){.ek-grid2{grid-template-columns:1fr}}
.ek-kv{display:flex;justify-content:space-between;gap:10px;padding:7px 0;border-bottom:1px solid var(--ek-line);font-size:13px}
.ek-kv:last-child{border-bottom:0}
.ek-note{background:color-mix(in oklab,var(--warning-500) 9%,var(--ek-bg));border:1px solid color-mix(in oklab,var(--warning-500) 35%,transparent);border-radius:10px;padding:10px 12px}
.ek-notes{margin-top:24px;padding:16px 18px;border:1px dashed color-mix(in oklab,var(--warning-500) 55%,transparent)}
</style>
<script>
window.ekipSes = window.ekipSes || function () {
    try {
        const C = window.AudioContext || window.webkitAudioContext; if (!C) return;
        const c = window.__ekipAc = window.__ekipAc || new C(); if (c.state === 'suspended') c.resume();
        [[880, 0], [1320, 0.13]].forEach(([f, t]) => {
            const o = c.createOscillator(), g = c.createGain(); o.type = 'sine'; o.frequency.value = f;
            g.gain.setValueAtTime(0.0001, c.currentTime + t); g.gain.exponentialRampToValueAtTime(0.18, c.currentTime + t + 0.02);
            g.gain.exponentialRampToValueAtTime(0.0001, c.currentTime + t + 0.22); o.connect(g); g.connect(c.destination);
            o.start(c.currentTime + t); o.stop(c.currentTime + t + 0.25);
        });
    } catch (e) {}
};
document.addEventListener('click', () => { try { window.__ekipAc && window.__ekipAc.state === 'suspended' && window.__ekipAc.resume(); } catch (e) {} }, { once: true });
</script>
