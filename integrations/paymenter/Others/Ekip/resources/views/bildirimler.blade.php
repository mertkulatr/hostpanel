<div class="ek ek-bell" wire:poll.15s="yokla"
    x-data="{ acik: false }"
    x-on:ekip-bildirim.window="
        const d = $event.detail;
        if (d.ses) window.ekipSes && window.ekipSes();
        if (d.masaustu && 'Notification' in window && Notification.permission === 'granted' && document.visibilityState !== 'visible') {
            try { const n = new Notification(d.baslik, { body: d.metin || '', tag: 'ekip', icon: '/marka/icon-192.png' }); n.onclick = () => { window.focus(); if (d.url) location.href = d.url; }; } catch (e) {}
        }
        if (navigator.setAppBadge) navigator.setAppBadge().catch(() => {});
    "
    x-on:keydown.escape.window="acik = false" x-on:click.outside="acik = false">
    <button type="button" class="ek-ib" style="font-size:20px" x-on:click="acik = !acik" title="Bildirimler">
        {{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon($rahatsizEtme ? 'ri-notification-off-line' : 'ri-notification-3-line') }}
        @if ($sayi)<span class="dot">{{ $sayi > 99 ? '99+' : $sayi }}</span>@endif
    </button>
    <div class="ek-card ek-pop" x-show="acik" x-transition.origin.top.right style="display:none">
        <div class="ek-pop-h">
            <span class="ek-b ek-grow">Bildirimler</span>
            @if ($sayi)<button type="button" class="ek-btn sm" wire:click="tumunuOku">Tümünü okundu say</button>@endif
        </div>
        <div class="ek-nlist">
            @forelse ($liste as $b)
                <div class="ek-n {{ $b->okundu_at ? '' : 'new' }}" wire:key="b-{{ $b->id }}" wire:click="oku({{ $b->id }})">
                    <span class="ic">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon(\Paymenter\Extensions\Others\Ekip\Models\Bildirim::IKONLAR[$b->tur] ?? 'ri-notification-3-line') }}</span>
                    <span class="ek-grow">
                        <span class="ek-small ek-b" style="display:block">{{ $b->baslik }}@if ($b->sayi > 1) <span class="ek-badge pri">{{ $b->sayi }}</span>@endif</span>
                        @if ($b->metin)<span class="ek-xs ek-muted" style="display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden">{{ $b->metin }}</span>@endif
                        <span class="ek-xs ek-muted">{{ $b->updated_at->diffForHumans() }}</span>
                    </span>
                </div>
            @empty
                <div class="ek-empty" style="padding:28px">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-notification-3-line', '', 'font-size:30px') }}Bildirim yok.</div>
            @endforelse
        </div>
        <div class="ek-set">
            <label class="ek-sw"><span>{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-volume-up-line') }} Bildirim sesi</span><input type="checkbox" wire:model.live="ses" x-on:change="if ($event.target.checked) window.ekipSes && window.ekipSes()"></label>
            <label class="ek-sw"><span>{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-computer-line') }} Masaüstü bildirimi <span class="ek-xs ek-muted">(sekme arka plandayken)</span></span>
                <input type="checkbox" wire:model.live="masaustu" x-on:change="if ($event.target.checked && 'Notification' in window && Notification.permission !== 'granted') Notification.requestPermission()"></label>
            <label class="ek-sw"><span>{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-moon-line') }} Rahatsız etmeyin <span class="ek-xs ek-muted">(sessiz, uyarı yok)</span></span><input type="checkbox" wire:model.live="rahatsizEtme"></label>
            @if ($liste->whereNotNull('okundu_at')->isNotEmpty())
                <button type="button" class="ek-btn sm" style="align-self:flex-start;margin-top:2px" wire:click="temizle">Okunanları temizle</button>
            @endif
        </div>
    </div>
</div>
