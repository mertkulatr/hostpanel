{{-- Site düzenleyici bloklarını sırayla çizer. Bilinmeyen blok türleri atlanır. --}}
@foreach ((class_exists(\Paymenter\Extensions\Others\Yonetim\Demo::class) ? \Paymenter\Extensions\Others\Yonetim\Demo::bloklar((array) ($blocks ?? [])) : ($blocks ?? [])) as $hpBlock)
    @php($hpType = preg_replace('/[^a-z_]/', '', (string) ($hpBlock['type'] ?? '')))
    @if ($hpType && view()->exists('site.blocks.' . $hpType))
        @include('site.blocks.' . $hpType, ['d' => $hpBlock['data'] ?? [], 'first' => $loop->first, 'compact' => $compact ?? false])
    @endif
@endforeach
