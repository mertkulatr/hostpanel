@php use Paymenter\Extensions\Others\Ekip\Admin\Pages\Mesajlar; @endphp
<x-filament-panels::page>
<div class="ek ek-col" style="gap:16px">
    <div style="position:relative;max-width:360px">
        {{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-search-line', 'ek-muted', 'position:absolute;left:10px;top:9px') }}
        <input class="ek-input" style="padding-left:32px" type="search" placeholder="Kişi ara" wire:model.live.debounce.250ms="ara">
    </div>

    @php
        $kart = function ($d, $derinlik = 0) use (&$kart, $cocuk, $online, $uid, $eslesir) {
            $uyeler = $d->uyeler->filter(fn ($u) => $eslesir($u->user))
                ->sortBy(fn ($u) => [$u->unvan ? ($u->unvan->yonetici ? 0 : 1) : 2, $u->unvan?->sira ?? 99, $u->user?->name]);
            return view('ekip::sirket-kart', compact('d', 'uyeler', 'online', 'uid', 'derinlik') + ['altlar' => $cocuk[$d->id] ?? collect(), 'kart' => $kart])->render();
        };
    @endphp

    @if ($kokler->isEmpty())
        <div class="ek-card ek-empty">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-organization-chart') }}Henüz departman tanımlanmamış. Ekip › Departmanlar sayfasından ekleyebilirsiniz.</div>
    @endif
    <div class="ek-org">
        @foreach ($kokler as $d)
            {!! $kart($d) !!}
        @endforeach
    </div>

    @if ($departmansiz->isNotEmpty())
        <div class="ek-card" style="padding:14px 0 8px">
            <div class="ek-section-t" style="padding:0 16px">Departmanı olmayan personel</div>
            <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr))">
                @foreach ($departmansiz as $p)
                    <a class="ek-person" style="text-decoration:none" href="{{ $p->id === $uid ? '#' : Mesajlar::getUrl(['kisi' => $p->id]) }}">
                        @include('ekip::av', ['u' => $p, 'on' => in_array($p->id, $online)])
                        <span class="ek-grow"><span class="ek-b ek-small ek-trunc" style="display:block">{{ $p->name }}</span><span class="ek-xs ek-muted">{{ $p->role?->name }}</span></span>
                    </a>
                @endforeach
            </div>
        </div>
    @endif
</div>
</x-filament-panels::page>
