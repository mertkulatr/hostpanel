@php
    $cat = !empty($d['category_id']) ? \App\Models\Category::find($d['category_id']) : null;
    $products = \App\Models\Product::where('hidden', false)
        ->when($cat, fn ($q) => $q->where('category_id', $cat->id))
        ->with(['category', 'plans'])->orderBy('sort')->get();
    $units = ['day' => 'gün', 'week' => 'hafta', 'month' => 'ay', 'year' => 'yıl'];
    $cols = match (true) { $products->count() >= 4 => 'lg:grid-cols-4 md:grid-cols-2', $products->count() == 3 => 'lg:grid-cols-3 md:grid-cols-2', $products->count() == 2 => 'md:grid-cols-2 max-w-4xl mx-auto', default => 'max-w-md mx-auto' };
@endphp
<section @if(!empty($d['anchor'])) id="{{ $d['anchor'] }}" @endif class="hp-section scroll-mt-24 bg-background">
    <div class="container">
        @if (!empty($d['title']) || !empty($d['subtitle']))
        <div class="mx-auto mb-12 max-w-2xl text-center">
            @if (!empty($d['title']))<h2 class="hp-h2">{{ $d['title'] }}</h2>@endif
            @if (!empty($d['subtitle']))<p class="hp-lead">{{ $d['subtitle'] }}</p>@endif
        </div>
        @endif

        <x-kur-seridi />
        @if ($products->isEmpty())
        <p class="text-center text-base/60">Henüz ürün eklenmedi. Yönetim panelinde Mağaza &gt; Ürünler bölümünden ekleyebilirsiniz.</p>
        @else
        <div class="grid gap-6 {{ $cols }}">
            @foreach ($products as $product)
            @php
                $hl = !empty($d['highlight']) && (int) $d['highlight'] === $product->id;
                $price = $product->price();
                $plan = $product->plans->first();
                $per = $plan && $plan->type === 'recurring' ? ($plan->billing_period > 1 ? $plan->billing_period . ' ' : '') . ($units[$plan->billing_unit] ?? $plan->billing_unit) : null;
                $canBuy = $product->stock !== 0 && ($price->available ?? true);
            @endphp
            <div class="relative flex flex-col rounded-2xl border p-7 transition {{ $hl ? 'border-primary bg-background shadow-2xl shadow-primary/15 ring-1 ring-primary lg:-translate-y-2' : 'border-neutral bg-background shadow-sm hover:-translate-y-1 hover:shadow-lg' }}">
                @if ($hl)
                <span class="absolute -top-3 left-1/2 -translate-x-1/2 rounded-full bg-primary px-3 py-1 text-xs font-bold text-white shadow">En popüler</span>
                @endif
                <div class="flex items-center gap-3">
                    @if ($product->image)
                    <img src="{{ Storage::url($product->image) }}" alt="{{ $product->name }}" loading="lazy" decoding="async" class="size-10 rounded-lg object-cover">
                    @endif
                    <h3 class="text-lg font-bold">{{ $product->name }}</h3>
                </div>
                @php
                    // KDV: "hariç" ayarında liste fiyatı + "+ KDV" ve KDV'li tutar, "dahil" ayarında "KDV dahildir"
                    $taxObj = config('settings.tax_enabled') ? \App\Classes\Settings::tax() : null;
                    $rate = $taxObj ? (float) $taxObj->rate : 0;
                    $taxName = $taxObj->name ?? 'KDV';
                    $excl = $rate > 0 && config('settings.tax_type', 'inclusive') === 'exclusive';
                @endphp
                <div class="mt-5 flex items-end gap-1">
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
                    @if ($canBuy)
                    <a href="{{ route('products.checkout', ['category' => $product->category, 'product' => $product->slug]) }}" wire:navigate
                        class="{{ $hl ? 'hp-btn-primary' : 'hp-btn-ghost' }} w-full">{{ $d['button'] ?? 'Hemen al' }}</a>
                    @else
                    <span class="hp-btn w-full cursor-not-allowed border border-neutral text-base/40">Tükendi</span>
                    @endif
                </div>
            </div>
            @endforeach
        </div>
        @endif
    </div>
</section>
