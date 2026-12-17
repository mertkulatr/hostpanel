{{-- $ekler: Ek koleksiyonu; $sinif: resim ızgarası sınıfı --}}
@php $__res = $ekler->filter->resimMi(); @endphp
@php $__dos = $ekler->reject->resimMi(); @endphp
@if ($__res->isNotEmpty())
    <div class="{{ $sinif ?? 'ek-imgs' }} {{ $__res->count() === 1 ? 'one' : 'multi' }}">
        @foreach ($__res as $e)
            <img src="{{ $e->url() }}" alt="{{ $e->ad }}" loading="lazy" @click="$dispatch('ekip-resim', { src: '{{ $e->url() }}', dl: '{{ $e->url(true) }}' })">
        @endforeach
    </div>
@endif
@foreach ($__dos as $e)
    <a class="ek-file" href="{{ $e->url($e->mime !== 'application/pdf') }}" target="_blank" rel="noopener">
        <span class="ext">{{ $e->uzanti() }}</span>
        <span class="ek-grow"><span class="ek-trunc" style="display:block;font-weight:600;font-size:13px">{{ $e->ad }}</span><span class="ek-xs" style="opacity:.75">{{ $e->boyutMetni() }}</span></span>
        {{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-download-2-line', '', 'opacity:.7') }}
    </a>
@endforeach
