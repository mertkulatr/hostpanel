@php
    $cat = !empty($d['category_id']) ? \App\Models\Category::find($d['category_id']) : null;
    $products = \App\Models\Product::where('hidden', false)
        ->when($cat, fn ($q) => $q->where('category_id', $cat->id))
        ->with(['category', 'plans', 'server', 'settings'])->orderBy('sort')->get();
    $units = ['day' => 'gün', 'week' => 'hafta', 'month' => 'ay', 'year' => 'yıl'];
    // Web Hosting / Mail Hosting sekmeleri: yalnızca e-posta sunan Hostpanel paketleri "Mail", diğerleri "Web"
    $hpSinif = \Paymenter\Extensions\Servers\Hostpanel\Hostpanel::class;
    $hpTur = function ($p) use ($hpSinif) {
        $sv = class_exists($hpSinif) ? $hpSinif::urunHizmetleri($p) : null;

        return $sv !== null && !in_array('web', $sv, true) ? 'mail' : 'web';
    };
    $gruplar = collect([
        'web' => ['ad' => 'Web Hosting', 'ikon' => 'ri-server-line', 'urunler' => $products->filter(fn ($p) => $hpTur($p) === 'web')->values()],
        'mail' => ['ad' => 'Mail Hosting', 'ikon' => 'ri-mail-line', 'urunler' => $products->filter(fn ($p) => $hpTur($p) === 'mail')->values()],
    ])->filter(fn ($g) => $g['urunler']->isNotEmpty());
    $ilk = $gruplar->keys()->first() ?? 'web';
    // KDV: "hariç" ayarında liste fiyatı + "+ KDV" ve KDV'li tutar, "dahil" ayarında "KDV dahildir"
    $taxObj = config('settings.tax_enabled') ? \App\Classes\Settings::tax() : null;
    $rate = $taxObj ? (float) $taxObj->rate : 0;
    $taxName = $taxObj->name ?? 'KDV';
    $hpDemo = class_exists(\Paymenter\Extensions\Others\Yonetim\Demo::class) && \Paymenter\Extensions\Others\Yonetim\Demo::aktif();
    $excl = $rate > 0 && config('settings.tax_type', 'inclusive') === 'exclusive';
@endphp
<section @if(!empty($d['anchor'])) id="{{ $d['anchor'] }}" @endif class="hp-section scroll-mt-24 bg-background" x-data="{ sekme: '{{ $ilk }}' }">
    <div class="container">
        @if (!empty($d['title']) || !empty($d['subtitle']))
        <div class="mx-auto mb-10 max-w-2xl text-center">
            @if (!empty($d['title']))<h2 class="hp-h2">{{ $d['title'] }}</h2>@endif
            @if (!empty($d['subtitle']))<p class="hp-lead">{{ $d['subtitle'] }}</p>@endif
        </div>
        @endif

        @if ($gruplar->count() > 1)
        <div class="mb-8 flex justify-center">
            <div role="tablist" aria-label="Paket türü" class="inline-flex gap-1 rounded-full border border-neutral bg-background-secondary p-1.5 shadow-sm">
                @foreach ($gruplar as $anahtar => $g)
                <button type="button" role="tab" :aria-selected="sekme === '{{ $anahtar }}'" @click="sekme = '{{ $anahtar }}'"
                    class="inline-flex items-center gap-2 rounded-full px-5 py-2.5 text-sm font-semibold transition sm:px-7"
                    :class="sekme === '{{ $anahtar }}' ? 'bg-primary text-white shadow-md shadow-primary/30' : 'text-base/70 hover:text-base hover:bg-background'">
                    <x-dynamic-component :component="$g['ikon']" class="size-4" />
                    {{ $g['ad'] }}
                    <span class="rounded-full px-2 py-0.5 text-xs" :class="sekme === '{{ $anahtar }}' ? 'bg-white/20' : 'bg-neutral/60'">{{ $g['urunler']->count() }}</span>
                </button>
                @endforeach
            </div>
        </div>
        @endif

        <x-kur-seridi />
        @if ($products->isEmpty())
        <p class="text-center text-base/60">Henüz ürün eklenmedi. Yönetim panelinde Mağaza &gt; Ürünler bölümünden ekleyebilirsiniz.</p>
        @else
        @foreach ($gruplar as $anahtar => $g)
        <div role="tabpanel" aria-label="{{ $g['ad'] }}" x-show="sekme === '{{ $anahtar }}'" @if($anahtar !== $ilk) x-cloak @endif
            x-data="{
                sol: false, sag: false,
                guncelle() { const e = this.$refs.ray; if (!e) return; this.sol = e.scrollLeft > 4; this.sag = e.scrollLeft + e.clientWidth < e.scrollWidth - 4; },
                kay(y) { const e = this.$refs.ray; const k = e.querySelector('[data-kart]'); e.scrollBy({ left: y * (k ? k.offsetWidth + 24 : e.clientWidth), behavior: 'smooth' }); }
            }"
            x-init="$nextTick(() => guncelle())" x-effect="sekme; $nextTick(() => guncelle())" @resize.window.debounce.150ms="guncelle()"
            class="relative">
            <div x-ref="ray" @scroll.debounce.50ms="guncelle()"
                class="flex snap-x snap-mandatory gap-6 overflow-x-auto scroll-smooth px-1 pt-5 pb-6 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden [&>*:first-child]:ms-auto [&>*:last-child]:me-auto">
                @foreach ($g['urunler'] as $product)
                @php
                    $hl = !empty($d['highlight']) && (int) $d['highlight'] === $product->id;
                    $price = $product->price();
                    $plan = $product->plans->first();
                    $per = $plan && $plan->type === 'recurring' ? ($plan->billing_period > 1 ? $plan->billing_period . ' ' : '') . ($units[$plan->billing_unit] ?? $plan->billing_unit) : null;
                    $canBuy = $product->stock !== 0 && ($price->available ?? true);
                @endphp
                <div data-kart class="relative flex w-[85%] shrink-0 snap-start flex-col rounded-2xl border p-7 transition sm:w-[calc((100%-1.5rem)/2)] lg:w-[calc((100%-3rem)/3)] xl:w-[calc((100%-4.5rem)/4)] {{ $hl ? 'border-primary bg-background shadow-2xl shadow-primary/15 ring-1 ring-primary' : 'border-neutral bg-background shadow-sm hover:-translate-y-1 hover:shadow-lg' }}">
                    @if ($hl)
                    <span class="absolute -top-3 left-1/2 -translate-x-1/2 rounded-full bg-primary px-3 py-1 text-xs font-bold text-white shadow">En popüler</span>
                    @endif
                    <div class="flex items-center gap-3">
                        @if ($product->image)
                        <img src="{{ Storage::url($product->image) }}" alt="{{ $product->name }}" loading="lazy" decoding="async" class="size-10 rounded-lg object-cover">
                        @endif
                        <h3 class="text-lg font-bold">{{ $product->name }}</h3>
                    </div>
                    <div class="mt-5 flex flex-wrap items-end gap-1">
                        <span class="text-4xl font-extrabold tracking-tight">{{ $price->formatted->price }}</span>
                        @if ($excl)<span class="mb-1 text-sm font-semibold text-base/60">+ {{ $taxName }}</span>@endif
                        @if ($per)<span class="mb-1 text-sm text-base/50">/ {{ $per }}</span>@endif
                    </div>
                    @if ($rate > 0)
                    <div class="mt-1 text-xs text-base/50">{{ $excl ? $taxName . ' dahil ' . $price->format(round($price->price * (1 + $rate / 100), 2)) : $taxName . ' dahildir' }}</div>
                    @endif
                    @if ($price->has_setup_fee ?? false)
                    <div class="mt-1 text-xs text-base/50">+ {{ $price->formatted->setup_fee }} kurulum</div>
                    @endif
                    @if ($product->description)
                    <div class="hp-features mt-6 text-sm text-base/75">{!! $product->description !!}</div>
                    @endif
                    <div class="mt-auto pt-7">
                        @if ($hpDemo)
                        <span class="hp-btn w-full cursor-default border border-neutral text-base/60">Örnek paket</span>
                        @elseif ($canBuy)
                        <a href="{{ route('products.checkout', ['category' => $product->category, 'product' => $product->slug]) }}" wire:navigate
                            class="{{ $hl ? 'hp-btn-primary' : 'hp-btn-ghost' }} w-full">{{ $d['button'] ?? 'Hemen al' }}</a>
                        @else
                        <span class="hp-btn w-full cursor-not-allowed border border-neutral text-base/40">Tükendi</span>
                        @endif
                    </div>
                </div>
                @endforeach
            </div>

            {{-- sağa / sola kaydırma --}}
            <button type="button" @click="kay(-1)" x-show="sol" x-transition.opacity aria-label="Önceki paketler"
                class="absolute -left-3 top-1/2 z-10 hidden size-11 -translate-y-1/2 items-center justify-center rounded-full border border-neutral bg-background-secondary shadow-lg transition hover:border-primary hover:text-primary sm:flex lg:-left-5">
                <x-ri-arrow-left-s-line class="size-6" />
            </button>
            <button type="button" @click="kay(1)" x-show="sag" x-transition.opacity aria-label="Sonraki paketler"
                class="absolute -right-3 top-1/2 z-10 hidden size-11 -translate-y-1/2 items-center justify-center rounded-full border border-neutral bg-background-secondary shadow-lg transition hover:border-primary hover:text-primary sm:flex lg:-right-5">
                <x-ri-arrow-right-s-line class="size-6" />
            </button>
            <div class="flex items-center justify-center gap-3" x-show="sol || sag">
                <button type="button" @click="kay(-1)" :disabled="!sol" aria-label="Önceki paketler"
                    class="flex size-10 items-center justify-center rounded-full border border-neutral transition hover:border-primary hover:text-primary disabled:opacity-30">
                    <x-ri-arrow-left-s-line class="size-5" />
                </button>
                <span class="text-sm text-base/60">{{ $g['urunler']->count() }} paket · kaydırarak diğerlerini görün</span>
                <button type="button" @click="kay(1)" :disabled="!sag" aria-label="Sonraki paketler"
                    class="flex size-10 items-center justify-center rounded-full border border-neutral transition hover:border-primary hover:text-primary disabled:opacity-30">
                    <x-ri-arrow-right-s-line class="size-5" />
                </button>
            </div>
        </div>
        @endforeach
        @endif
    </div>
</section>
