<div>
    <x-filament::modal id="hp-paket-degistir" width="2xl">
        <x-slot name="trigger">
            <x-filament::button color="gray" icon="ri-arrow-up-down-line">Paketi değiştir</x-filament::button>
        </x-slot>
        <x-slot name="heading">Paketi değiştir (yükselt / düşür)</x-slot>
        <x-slot name="description">Mevcut paket: <b>{{ $hizmet->product->name }}</b>. Hostpanel'deki siteler, veritabanları ve e-postalar korunur; yalnızca kotalar ve haklar değişir.</x-slot>

        {{-- Eklenti görünümleri Filament'in derlenmiş CSS'ine girmez: renkler burada tanımlanır --}}
        <style>
            .hp-pd{display:flex;flex-direction:column;gap:1rem;font-size:.875rem}
            .hp-pd-kart{border:1px solid rgba(127,127,127,.25);border-radius:.75rem;padding:.85rem 1rem}
            .hp-pd-izgara{display:grid;grid-template-columns:1fr;gap:.25rem 1.5rem}
            @media (min-width:640px){.hp-pd-izgara{grid-template-columns:1fr 1fr}}
            .hp-pd-soluk{opacity:.65}
            .hp-pd-ok,.hp-pd-uyari,.hp-pd-hata{border-radius:.75rem;padding:.75rem 1rem;line-height:1.45}
            .hp-pd-ok{background:rgba(22,163,74,.10);border:1px solid rgba(22,163,74,.35);color:#15803d}
            .hp-pd-hata{background:rgba(220,38,38,.08);border:1px solid rgba(220,38,38,.35);color:#b91c1c}
            .hp-pd-uyari{background:rgba(217,119,6,.08);border:1px solid rgba(217,119,6,.35)}
            .dark .hp-pd-ok{color:#4ade80}
            .dark .hp-pd-hata{color:#f87171}
            .hp-pd-hata ul{list-style:disc;padding-inline-start:1.25rem;margin:.25rem 0 0}
            .hp-pd-etiket{display:inline-block;margin-inline-start:.35rem;border-radius:.375rem;padding:.1rem .45rem;font-size:.75rem;font-weight:600;vertical-align:middle}
            .hp-pd-yukari{background:rgba(22,163,74,.15);color:#15803d}
            .hp-pd-asagi{background:rgba(217,119,6,.15);color:#b45309}
            .dark .hp-pd-yukari{color:#4ade80}
            .dark .hp-pd-asagi{color:#fbbf24}
        </style>
        <div class="hp-pd">
            <div style="display:flex;flex-direction:column;gap:.35rem">
                <span style="font-weight:500">Yeni paket</span>
                <x-filament::input.wrapper>
                    <x-filament::input.select wire:model.live="hedef">
                        <option value="">Paket seçin…</option>
                        @foreach($adaylar as $a)
                            <option value="{{ $a->id }}">{{ $a->name }}</option>
                        @endforeach
                    </x-filament::input.select>
                </x-filament::input.wrapper>
                @if($adaylar->isEmpty())<span class="hp-pd-soluk" style="font-size:.75rem">Bu sunucuda başka paket yok.</span>@endif
            </div>

            @if($talep)
                <div class="hp-pd-uyari">
                    <div style="font-weight:600">Müşterinin bekleyen paket düşürme talebi: {{ $talep['eski_urun'] ?? '' }} → {{ $talep['yeni_urun'] ?? '' }}</div>
                    <div class="hp-pd-soluk" style="font-size:.8125rem">Geçiş {{ \Carbon\Carbon::parse($talep['gecis'])->translatedFormat('d F Y') }} tarihinde otomatik yapılacak{{ !empty($talep['siteler']) ? ' (silinecek site: ' . implode(', ', $talep['siteler']) . ')' : '' }}. Buradan paket değiştirirseniz talep iptal edilir.</div>
                    @if(!empty($talep['hata']))<div class="hp-pd-hata" style="margin-top:.35rem">Son deneme başarısız: {{ $talep['hata'] }}</div>@endif
                </div>
            @endif
            @if($kontrol)
                @php($k = $kontrol['kullanim'])
                @php($pk = $kontrol['paket'])
                @if($pk)
                    @php($hp = \Paymenter\Extensions\Servers\Hostpanel\Hostpanel::class)
                    @php($webVar = in_array('web', (array) ($pk['services'] ?? ['web', 'mail']), true))
                    <div class="hp-pd-kart">
                        <div style="font-weight:600;margin-bottom:.35rem">{{ $secili->name }}@if($kontrol['yon'] === 'yukselt')<span class="hp-pd-etiket hp-pd-yukari">yükseltme</span>@elseif($kontrol['yon'] === 'dusur')<span class="hp-pd-etiket hp-pd-asagi">düşürme</span>@endif</div>
                        <div class="hp-pd-izgara">
                            <div>Hesap türü: <b>{{ $pk['tur'] }}</b></div>
                            @if($webVar)
                            <div>Web disk: <b>{{ $pk['disk_mb'] ? $hp::boyut($pk['disk_mb']) : 'sınırsız' }}</b>@if($k) <span class="hp-pd-soluk">(kullanılan {{ $hp::boyut($pk['mail_mb'] ? $k['web_mb'] : $k['web_mb'] + $k['posta_mb']) }})</span>@endif</div>
                            <div>E-posta disk: <b>{{ $pk['mail_mb'] ? $hp::boyut($pk['mail_mb']) : 'web ile ortak' }}</b>@if($k && $pk['mail_mb']) <span class="hp-pd-soluk">(kullanılan {{ $hp::boyut($k['posta_mb']) }})</span>@endif</div>
                            <div>Site hakkı: <b>{{ $pk['max_sites'] ?: 'sınırsız' }}</b>@if($k) <span class="hp-pd-soluk">(var: {{ $k['site'] }})</span>@endif</div>
                            <div>Veritabanı: <b>{{ ($pk['max_dbs'] ?? 0) ?: 'sınırsız' }}</b>@if($k) <span class="hp-pd-soluk">(var: {{ $k['db'] }})</span>@endif</div>
                            <div>FTP hesabı: <b>{{ ($pk['max_ftp'] ?? 0) ?: 'sınırsız' }}</b>@if($k) <span class="hp-pd-soluk">(var: {{ ($k['ftp'] ?? 0) }})</span>@endif</div>
                            @else
                            <div>E-posta disk: <b>{{ $pk['disk_mb'] ? $hp::boyut($pk['disk_mb']) : 'sınırsız' }}</b>@if($k) <span class="hp-pd-soluk">(kullanılan {{ $hp::boyut($k['posta_mb']) }})</span>@endif</div>
                            <div>Web sitesi: <b>yok</b> <span class="hp-pd-soluk">(yalnızca e-posta)</span>@if($k && $k['site']) <span class="hp-pd-soluk">(var: {{ $k['site'] }})</span>@endif</div>
                            @endif
                            <div>Posta kutusu: <b>{{ $pk['max_mailboxes'] ?: 'sınırsız' }}</b>@if(!empty($pk['mailbox_mb'])) <span class="hp-pd-soluk">(kutu başı {{ $hp::boyut($pk['mailbox_mb']) }})</span>@endif @if($k) <span class="hp-pd-soluk">(var: {{ $k['kutu'] }})</span>@endif</div>
                        </div>
                    </div>
                @endif
                @if($kontrol['uygun'])
                    <div class="hp-pd-ok">Mevcut kullanım bu pakete sığıyor; geçiş veri kaybı olmadan yapılabilir.</div>
                @else
                    <div class="hp-pd-hata">
                        <div style="font-weight:600">Bu pakete geçilemez:</div>
                        <ul>@foreach($kontrol['sorunlar'] as $m)<li>{{ $m }}</li>@endforeach</ul>
                    </div>
                    @if($kontrol['site_sil'] > 0 && $silSonra && $silSonra['uygun'])
                    @php($hepsi = $kontrol['site_sil'] >= count($kontrol['siteler']))
                    <div class="hp-pd-uyari">
                        <div style="font-weight:600">{{ $hepsi ? 'Bu pakete geçerken şu siteler silinir' : 'Silinecek siteyi seçin (en az ' . $kontrol['site_sil'] . ')' }}</div>
                        @foreach($kontrol['siteler'] as $d)
                            <label style="display:flex;align-items:center;gap:.5rem;margin-top:.35rem">
                                <x-filament::input.checkbox wire:model.live="silinecek" value="{{ $d }}" :disabled="$hepsi" />
                                <span style="font-weight:600">{{ $d }}</span>
                            </label>
                        @endforeach
                        <div class="hp-pd-soluk" style="font-size:.8125rem;margin-top:.35rem">Siteler ancak paket değişikliği uygulanırken, yeni paketin sığdığı denetlendikten sonra silinir. Dosyalar ve veritabanı dökümleri Hostpanel sunucusunda yedek klasörüne (_deleted) arşivlenir. E-postalar etkilenmez.</div>
                        @if($secimle && !$secimle['uygun'])<div class="hp-pd-hata" style="margin-top:.35rem">{{ implode(' ', $secimle['sorunlar']) }}</div>@endif
                    </div>
                    @endif
                @endif
                @unless($planVar)<div class="hp-pd-hata">Seçilen paketin fiyat planı yok.</div>@endunless
            @endif

            <label style="display:flex;align-items:flex-start;gap:.5rem">
                <x-filament::input.checkbox wire:model="fiyat" style="margin-top:.15rem" />
                <span>Hizmet fiyatını yeni pakete göre güncelle <span class="hp-pd-soluk" style="display:block;font-size:.75rem">Bekleyen yenileme faturası varsa o da yeni fiyata çekilir. Kapalıysa mevcut fiyat korunur.</span></span>
            </label>

            @if($hata)<div class="hp-pd-hata">{{ $hata }}</div>@endif
        </div>

        <x-slot name="footerActions">
            @php($silMod = $kontrol && !$kontrol['uygun'] && $kontrol['site_sil'] > 0 && $silSonra && $silSonra['uygun'])
            @if($silMod)
            <x-filament::button color="danger" icon="heroicon-o-trash" wire:click="uygula" wire:loading.attr="disabled"
                wire:confirm="{{ 'Seçilen siteler (' . implode(', ', $silinecek) . ') silinecek ve paket ' . $secili->name . ' olarak değiştirilecek. Devam edilsin mi?' }}"
                :disabled="!$secimle || !$secimle['uygun'] || !$planVar">
                <span wire:loading.remove wire:target="uygula">Web sitesini sil ve paketi değiştir</span>
                <span wire:loading wire:target="uygula">Uygulanıyor…</span>
            </x-filament::button>
            @else
            <x-filament::button wire:click="uygula" wire:loading.attr="disabled" :disabled="!$secili || ($kontrol && !$kontrol['uygun']) || !$planVar">
                <span wire:loading.remove wire:target="uygula">Paketi değiştir</span>
                <span wire:loading wire:target="uygula">Uygulanıyor…</span>
            </x-filament::button>
            @endif
            <x-filament::button color="gray" x-on:click="close">Vazgeç</x-filament::button>
        </x-slot>
    </x-filament::modal>
</div>
