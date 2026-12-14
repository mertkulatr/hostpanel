{{-- Ek önizleme penceresi (müşteri ve yönetim tarafında ortak). 'ek-ac' olayıyla açılır. --}}
<style>
    .ek-liste{display:flex;flex-wrap:wrap;gap:.5rem;margin-top:.6rem}
    .ek-kart{display:flex;align-items:center;gap:.55rem;max-width:100%;padding:.35rem .6rem .35rem .35rem;border-radius:.6rem;border:1px solid rgba(127,127,127,.3);background:rgba(127,127,127,.1);color:inherit;text-align:left;cursor:zoom-in;transition:background .15s,border-color .15s}
    .ek-kart:hover,.ek-kart:focus-visible{background:rgba(127,127,127,.2);border-color:rgba(127,127,127,.55);outline:none}
    .ek-kucuk{width:3rem;height:3rem;object-fit:cover;border-radius:.4rem;flex:none;background:rgba(127,127,127,.2)}
    .ek-ikon{width:3rem;height:3rem;flex:none;display:flex;align-items:center;justify-content:center;border-radius:.4rem;font:700 .7rem/1 system-ui,sans-serif;letter-spacing:.03em;color:#fff;background:#64748b}
    .ek-ikon-pdf{background:#dc2626}.ek-ikon-metin{background:#475569}.ek-ikon-video{background:#7c3aed}.ek-ikon-ses{background:#0891b2}.ek-ikon-yok{background:#2563eb}
    .ek-yazi{display:flex;flex-direction:column;min-width:0}
    .ek-ad{font-size:.85rem;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:14rem}
    .ek-boyut{font-size:.72rem;opacity:.7}
    .ekm{position:fixed;inset:0;z-index:2147483000;display:flex;flex-direction:column;background:rgba(8,10,15,.96);color:#f1f5f9;font-family:system-ui,-apple-system,"Segoe UI",sans-serif}
    .ekm-ust{display:flex;align-items:center;gap:.5rem;padding:.6rem .75rem;background:rgba(0,0,0,.4);flex-wrap:wrap}
    .ekm-baslik{flex:1;min-width:0}
    .ekm-ad{font-weight:600;font-size:.95rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
    .ekm-alt{font-size:.75rem;opacity:.7}
    .ekm-btn{display:inline-flex;align-items:center;justify-content:center;gap:.35rem;min-height:2.5rem;min-width:2.5rem;padding:0 .9rem;border-radius:.5rem;border:1px solid rgba(255,255,255,.25);background:rgba(255,255,255,.08);color:#fff;font-size:.85rem;font-weight:600;text-decoration:none;cursor:pointer}
    .ekm-btn:hover{background:rgba(255,255,255,.18)}
    .ekm-btn-ana{background:#2563eb;border-color:#2563eb}.ekm-btn-ana:hover{background:#1d4ed8}
    .ekm-govde{position:relative;flex:1;min-height:0;display:flex;align-items:center;justify-content:center;padding:.75rem;overflow:auto}
    .ekm-resim{max-width:100%;max-height:100%;object-fit:contain;border-radius:.25rem;cursor:zoom-in;background:repeating-conic-gradient(#3332 0 25%,#0000 0 50%) 50%/16px 16px}
    .ekm-resim.ekm-buyuk{max-width:none;max-height:none;cursor:zoom-out}
    .ekm-govde.ekm-kaydir{align-items:flex-start;justify-content:flex-start}
    .ekm-cerceve{width:100%;height:100%;border:0;border-radius:.25rem;background:#fff}
    .ekm-metin{width:100%;max-width:70rem;height:100%;margin:0;overflow:auto;padding:1rem;border-radius:.4rem;background:#0f172a;color:#e2e8f0;font:13px/1.5 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;white-space:pre-wrap;word-break:break-word}
    .ekm-medya{max-width:100%;max-height:100%}
    .ekm-yok{text-align:center;max-width:26rem}
    .ekm-yok .ek-ikon{width:4.5rem;height:4.5rem;margin:0 auto 1rem;font-size:1rem}
    .ekm-ok{position:absolute;top:50%;transform:translateY(-50%);width:2.75rem;height:2.75rem;border-radius:999px;border:0;background:rgba(0,0,0,.55);color:#fff;font-size:1.5rem;line-height:1;cursor:pointer;z-index:2}
    .ekm-ok:hover{background:rgba(0,0,0,.8)}
    .ekm-sol{left:.5rem}.ekm-sag{right:.5rem}
    @media (max-width:640px){.ekm-btn span.ekm-uzun{display:none}.ekm-btn{padding:0 .65rem}.ek-ad{max-width:10rem}}
</style>
<div wire:ignore>
    <div class="ekm" x-cloak style="display:none" role="dialog" aria-modal="true" aria-label="Ek önizleme"
        x-data="{
            acik: false, liste: [], i: 0, buyuk: false, metin: '', yukleniyor: false,
            get e() { return this.liste[this.i] || {}; },
            ac(d) { this.liste = d.liste || []; this.i = d.i || 0; this.acik = true; this.goster(); document.documentElement.style.overflow = 'hidden'; this.$nextTick(() => this.$refs.kapat && this.$refs.kapat.focus()); },
            kapat() { if (!this.acik) return; this.acik = false; this.metin = ''; document.documentElement.style.overflow = ''; },
            git(n) { if (this.liste.length < 2) return; this.i = (this.i + n + this.liste.length) % this.liste.length; this.goster(); },
            goster() {
                this.buyuk = false; this.metin = '';
                if (this.e.tur === 'metin') {
                    this.yukleniyor = true;
                    fetch(this.e.goster, { credentials: 'same-origin' }).then(r => r.ok ? r.text() : Promise.reject())
                        .then(t => { this.metin = t; }).catch(() => { this.metin = 'Dosya okunamadı. İndirerek açabilirsiniz.'; })
                        .finally(() => { this.yukleniyor = false; });
                }
            }
        }"
        x-show="acik" x-transition.opacity.duration.150ms
        x-on:ek-ac.window="ac($event.detail)"
        x-on:keydown.escape.window="kapat()"
        x-on:keydown.arrow-right.window="acik && git(1)"
        x-on:keydown.arrow-left.window="acik && git(-1)">
        <div class="ekm-ust">
            <div class="ekm-baslik">
                <div class="ekm-ad" x-text="e.ad"></div>
                <div class="ekm-alt"><span x-text="e.boyut"></span><span x-show="liste.length > 1" x-text="' · ' + (i + 1) + ' / ' + liste.length"></span></div>
            </div>
            <a class="ekm-btn" x-show="e.goster && e.tur === 'pdf'" :href="e.goster" target="_blank" rel="noopener" title="Yeni sekmede aç">↗<span class="ekm-uzun">Yeni sekme</span></a>
            <a class="ekm-btn ekm-btn-ana" :href="e.indir" download title="İndir">⤓<span class="ekm-uzun">İndir</span></a>
            <button type="button" class="ekm-btn" x-ref="kapat" x-on:click="kapat()" title="Kapat (Esc)">✕<span class="ekm-uzun">Kapat</span></button>
        </div>
        <div class="ekm-govde" :class="{ 'ekm-kaydir': buyuk }" x-on:click.self="kapat()">
            <button type="button" class="ekm-ok ekm-sol" x-show="liste.length > 1" x-on:click="git(-1)" aria-label="Önceki">‹</button>
            <template x-if="acik && e.tur === 'resim'">
                <img class="ekm-resim" :class="{ 'ekm-buyuk': buyuk }" :src="e.goster" :alt="e.ad" x-on:click="buyuk = !buyuk" title="Yakınlaştırmak için tıklayın">
            </template>
            <template x-if="acik && e.tur === 'pdf'">
                <iframe class="ekm-cerceve" :src="e.goster" :title="e.ad"></iframe>
            </template>
            <template x-if="acik && e.tur === 'video'">
                <video class="ekm-medya" :src="e.goster" controls playsinline preload="metadata"></video>
            </template>
            <template x-if="acik && e.tur === 'ses'">
                <audio :src="e.goster" controls preload="metadata" style="width:min(32rem,100%)"></audio>
            </template>
            <template x-if="acik && e.tur === 'metin'">
                <pre class="ekm-metin" x-text="yukleniyor ? 'Yükleniyor…' : metin"></pre>
            </template>
            <template x-if="acik && e.tur === 'yok'">
                <div class="ekm-yok">
                    <div class="ek-ikon ek-ikon-yok" x-text="e.etiket"></div>
                    <p style="margin:0 0 1rem">Bu dosya türü tarayıcıda görüntülenemiyor. İndirip bilgisayarınızdaki uygun programla açabilirsiniz.</p>
                    <a class="ekm-btn ekm-btn-ana" :href="e.indir" download>⤓ İndir</a>
                </div>
            </template>
            <button type="button" class="ekm-ok ekm-sag" x-show="liste.length > 1" x-on:click="git(1)" aria-label="Sonraki">›</button>
        </div>
    </div>
</div>
