{{-- Destek talebi mesajının ekleri: tıklanınca önizleme penceresinde açılır (yonetim::ek-onizleme) --}}
@php($ekListe = collect($attachments)->map(fn ($a) => \Paymenter\Extensions\Others\Yonetim\Destek::bilgi($a))->values()->all())
@if (count($ekListe))
    <div class="ek-liste">
        @foreach ($ekListe as $i => $e)
            <button type="button" class="ek-kart" title="{{ $e['ad'] }}"
                x-data x-on:click.prevent="$dispatch('ek-ac', { liste: {{ \Illuminate\Support\Js::from($ekListe) }}, i: {{ $i }} })">
                @if ($e['tur'] === 'resim')
                    <img src="{{ $e['goster'] }}" alt="" loading="lazy" class="ek-kucuk">
                @else
                    <span class="ek-ikon ek-ikon-{{ $e['tur'] }}">{{ $e['etiket'] }}</span>
                @endif
                <span class="ek-yazi">
                    <span class="ek-ad">{{ $e['ad'] }}</span>
                    <span class="ek-boyut">{{ $e['boyut'] }}{{ $e['tur'] === 'yok' ? ' · indir' : ' · görüntüle' }}</span>
                </span>
            </button>
        @endforeach
    </div>
@endif
