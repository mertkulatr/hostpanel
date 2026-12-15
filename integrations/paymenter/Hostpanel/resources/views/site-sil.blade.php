<div x-data="{ acik: false }" class="hp-site-sil" style="margin-top:.5rem">
    <style>
        .hp-site-sil .hp-ss-btn{display:inline-flex;align-items:center;gap:.35rem;border:0;border-radius:.5rem;padding:.4rem .75rem;font-size:.8125rem;font-weight:600;cursor:pointer;line-height:1.2}
        .hp-site-sil .hp-ss-sil{background:#dc2626;color:#fff}
        .hp-site-sil .hp-ss-sil:hover{background:#b91c1c}
        .hp-site-sil .hp-ss-sil[disabled]{opacity:.5;cursor:not-allowed}
        .hp-site-sil .hp-ss-vaz{background:transparent;color:inherit;border:1px solid rgba(127,127,127,.35)}
        .hp-site-sil .hp-ss-kutu{margin-top:.5rem;border:1px solid rgba(220,38,38,.45);background:rgba(220,38,38,.07);border-radius:.6rem;padding:.75rem;font-size:.8125rem;line-height:1.45}
        .hp-site-sil .hp-ss-in{width:100%;margin:.5rem 0;border:1px solid rgba(127,127,127,.45);border-radius:.45rem;padding:.4rem .6rem;font-size:.875rem;background:transparent;color:inherit}
        .hp-site-sil .hp-ss-hata{margin-top:.4rem;color:#dc2626;font-weight:600}
    </style>
    <div style="display:flex;align-items:center;justify-content:space-between;gap:.5rem;flex-wrap:wrap">
        <span style="font-weight:600;word-break:break-all">{{ $domain }}</span>
        <button type="button" class="hp-ss-btn hp-ss-sil" x-show="!acik" x-on:click.prevent.stop="acik = true">Web sitesini sil</button>
    </div>
    <div x-show="acik" x-cloak class="hp-ss-kutu" x-on:click.stop>
        <div style="font-weight:700;margin-bottom:.25rem">{{ $domain }} kalıcı olarak silinsin mi?</div>
        <div>Sitenin dosyaları, veritabanları, SSL sertifikası ve zamanlanmış görevleri kaldırılır; bu işlem
            @if($yonetim) panelden geri alınamaz. Dosyalar ve veritabanı dökümleri sunucuda yedek klasöründe (_deleted) arşivlenir.
            @else geri alınamaz. Önemli dosyalarınızı ve veritabanlarınızı önceden indirmenizi öneririz. E-posta hesaplarınız etkilenmez.
            @endif</div>
        <label style="display:block;margin-top:.5rem">Onaylamak için alan adını yazın: <b>{{ $domain }}</b>
            <input type="text" class="hp-ss-in" wire:model.live="onay" autocomplete="off" spellcheck="false" placeholder="{{ $domain }}" x-on:keydown.enter.prevent>
        </label>
        <div style="display:flex;gap:.5rem;flex-wrap:wrap">
            <button type="button" class="hp-ss-btn hp-ss-sil" wire:click="sil" wire:loading.attr="disabled" wire:target="sil"
                @disabled(mb_strtolower(trim($onay)) !== mb_strtolower($domain))>
                <span wire:loading.remove wire:target="sil">Web sitesini sil</span>
                <span wire:loading wire:target="sil">Siliniyor…</span>
            </button>
            <button type="button" class="hp-ss-btn hp-ss-vaz" x-on:click.prevent.stop="acik = false">Vazgeç</button>
        </div>
        @if($hata)<div class="hp-ss-hata">{{ $hata }}</div>@endif
    </div>
</div>
