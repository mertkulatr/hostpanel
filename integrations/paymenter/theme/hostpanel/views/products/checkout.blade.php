{{-- Sipariş sayfası: solda ürün bilgileri (tam metin), sağda alan adı / seçenekler ve sipariş özeti --}}
<div class="container my-10 md:my-14 grid gap-6 lg:grid-cols-12 lg:items-start">
    <div class="hp-card p-6 lg:col-span-7">
        <h1 class="text-3xl font-bold">{{ $product->name }}</h1>
        @if ($product->category)
        <p class="mt-1 text-sm text-base/60">{{ $product->category->name }}</p>
        @endif
        <div class="mt-5 flex flex-col gap-4 sm:flex-row">
            @if ($product->image)
                <img src="{{ Storage::url($product->image) }}" alt="{{ $product->name }}" class="max-w-40 self-start rounded-lg">
            @endif
            <article class="hp-prose prose prose-sm max-w-none dark:prose-invert">
                {!! $product->description !!}
            </article>
        </div>
    </div>

    <div class="flex flex-col gap-6 lg:col-span-5 lg:sticky lg:top-24">
        <div class="hp-card flex flex-col gap-4 p-6">
            @php $hpPlanlar = $product->availablePlans(); @endphp
            <div>
                <p class="mb-2 text-sm font-semibold">Fatura dönemi</p>
                <div class="grid gap-2 {{ $hpPlanlar->count() > 1 ? 'sm:grid-cols-2' : '' }}">
                    @foreach ($hpPlanlar as $availablePlan)
                    @php
                        $hpF = $availablePlan->price();
                        $hpDonem = $availablePlan->type === 'recurring'
                            ? ($availablePlan->billing_period > 1 ? $availablePlan->billing_period . ' ' : '') . trans_choice(__('services.billing_cycles.' . $availablePlan->billing_unit), $availablePlan->billing_period)
                            : ($availablePlan->type === 'free' ? 'ücretsiz' : 'tek seferlik');
                    @endphp
                    <label class="flex cursor-pointer items-center gap-3 rounded-xl border p-3 transition {{ $plan_id == $availablePlan->id ? 'border-primary bg-primary/10' : 'border-neutral hover:border-primary/50' }}">
                        <input type="radio" name="plan_id" value="{{ $availablePlan->id }}" wire:model.live="plan_id" class="accent-primary">
                        <span class="flex flex-col">
                            <span class="font-semibold">{{ $availablePlan->name }}</span>
                            <span class="text-sm text-base/70">{{ $hpF->formatted->price }}@if ($availablePlan->type === 'recurring') / {{ $hpDonem }}@else ({{ $hpDonem }})@endif
                                @if ($hpF->has_setup_fee) + {{ $hpF->formatted->setup_fee }} {{ __('product.setup_fee') }}@endif</span>
                        </span>
                    </label>
                    @endforeach
                </div>
            </div>

            @foreach ($product->configOptions as $configOption)
                @php
                    $showPriceTag = $configOption->children->filter(fn ($value) => !$value->price(billing_period: $plan->billing_period, billing_unit: $plan->billing_unit)->is_free)->count() > 0;
                @endphp
                <x-form.configoption :config="$configOption" :name="'configOptions.' . $configOption->id" :showPriceTag="$showPriceTag" :plan="$plan">
                    @if ($configOption->type == 'select')
                        @foreach ($configOption->children as $configOptionValue)
                            <option value="{{ $configOptionValue->id }}">
                                {{ $configOptionValue->name }}
                                {{ ($showPriceTag && $configOptionValue->price(billing_period: $plan->billing_period, billing_unit: $plan->billing_unit)->available) ? ' - ' . $configOptionValue->price(billing_period: $plan->billing_period, billing_unit: $plan->billing_unit) : '' }}
                            </option>
                        @endforeach
                    @elseif($configOption->type == 'radio')
                        @foreach ($configOption->children as $configOptionValue)
                            <div class="flex items-center gap-2">
                                <input type="radio" id="{{ $configOptionValue->id }}" name="{{ $configOption->id }}"
                                    wire:model.live="configOptions.{{ $configOption->id }}"
                                    value="{{ $configOptionValue->id }}" />
                                <label for="{{ $configOptionValue->id }}">
                                    {{ $configOptionValue->name }}
                                    {{ ($showPriceTag && $configOptionValue->price(billing_period: $plan->billing_period, billing_unit: $plan->billing_unit)->available) ? ' - ' . $configOptionValue->price(billing_period: $plan->billing_period, billing_unit: $plan->billing_unit) : '' }}
                                </label>
                            </div>
                        @endforeach
                    @endif
                </x-form.configoption>
            @endforeach

            @foreach ($this->getCheckoutConfig() as $configOption)
                @php $configOption = (object) $configOption; @endphp
                <x-form.configoption :config="$configOption" :name="'checkoutConfig.' . $configOption->name">
                    @if ($configOption->type == 'select')
                        @foreach ($configOption->options as $configOptionValue => $configOptionValueName)
                            <option value="{{ $configOptionValue }}">
                                {{ $configOptionValueName }}
                            </option>
                        @endforeach
                    @elseif($configOption->type == 'radio')
                        @foreach ($configOption->options as $configOptionValue => $configOptionValueName)
                            <div class="flex items-center gap-2">
                                <input type="radio" id="{{ $configOptionValue }}" name="{{ $configOption->name }}"
                                    wire:model.live="checkoutConfig.{{ $configOption->name }}"
                                    value="{{ $configOptionValue }}" />
                                <label for="{{ $configOptionValue }}">
                                    {{ $configOptionValueName }}
                                </label>
                            </div>
                        @endforeach
                    @endif
                </x-form.configoption>
            @endforeach
        </div>

        <div class="hp-card flex flex-col gap-2 p-6" x-data="{
            kod: '', k: null, m: null, yukleniyor: false,
            init() {
                // dönem veya seçenek değişince tutar değişir: kuponu yeniden hesapla
                const yenile = () => { if (this.k) this.dene() };
                $wire.$watch('plan_id', yenile);
                $wire.$watch('configOptions', yenile);
            },
            async dene() {
                if (!this.kod.trim()) return;
                this.yukleniyor = true;
                try {
                    const r = await $wire.hpKupon(this.kod);
                    this.k = r && r.ok ? r : null;
                    this.m = r ? r.mesaj : null;
                } finally { this.yukleniyor = false; }
            },
        }">
            <h2 class="mb-2 text-2xl font-semibold">
                {{ __('product.order_summary') }}
            </h2>
            @if ($total->total_tax > 0)
                <div class="font-semibold flex justify-between">
                    <h4>{{ __('invoices.subtotal') }}:</h4> <span x-text="k ? k.ara : @js($total->format($total->subtotal))"></span>
                </div>
                <div class="font-semibold flex justify-between">
                    <h4>{{ \App\Classes\Settings::tax()->name }} ({{ \App\Classes\Settings::tax()->rate }}%):</h4> <span x-text="k ? k.vergi : @js($total->formatted->total_tax)"></span>
                </div>
            @endif
            <template x-if="k">
                <div class="font-semibold flex justify-between text-green-500">
                    <h4>İndirim (<span x-text="k.kod"></span>):</h4> <span x-text="'-' + k.indirim"></span>
                </div>
            </template>
            <div class="text-lg font-semibold flex justify-between">
                <h4>{{ __('product.total_today') }}:</h4> <span x-text="k ? k.toplam : @js((string) $total)"></span>
            </div>
            @if ($total->setup_fee > 0 && $plan->type == 'recurring')
                <div class="font-semibold flex justify-between">
                    <h4>{{ __('product.then_after_x', ['time' => $plan->billing_period . ' ' . trans_choice(__('services.billing_cycles.' . $plan->billing_unit), $plan->billing_period)]) }}:
                    </h4> {{ $total->format($total->price) }}
                </div>
            @endif

            <div class="mt-3 border-t border-neutral pt-4">
                <label for="hp-promosyon" class="mb-1 block text-sm font-semibold">Promosyon kodu</label>
                <div class="flex gap-2">
                    <input id="hp-promosyon" type="text" x-model="kod" @keydown.enter.prevent="dene()" @input="k = null; m = null" autocomplete="off"
                        placeholder="Kodunuz varsa yazın"
                        class="w-full rounded-md border border-neutral bg-background-secondary px-3 py-2 text-sm uppercase placeholder:normal-case focus:border-primary focus:outline-none">
                    <button type="button" @click="dene()" :disabled="!!(yukleniyor || !kod.trim())"
                        class="shrink-0 rounded-md border border-neutral px-4 py-2 text-sm font-semibold transition hover:border-primary hover:text-primary disabled:opacity-50">Uygula</button>
                </div>
                <p x-show="m" x-cloak x-text="m" class="mt-1 text-sm" :class="k ? 'text-green-500' : 'text-red-500'"></p>
            </div>

            @if (($product->stock > 0 || !$product->stock) && $product->price()->available)
                <div class="mt-2 flex flex-col gap-2">
                    <x-button.primary type="button" @click="$wire.hpSepet(kod, 'sepet')" wire:loading.attr="disabled" wire:target="hpSepet">
                        <x-loading target="hpSepet" />
                        <div wire:loading.remove wire:target="hpSepet">Hemen satın al</div>
                    </x-button.primary>
                    <button type="button" @click="$wire.hpSepet(kod, 'devam')" wire:loading.attr="disabled" wire:target="hpSepet"
                        class="inline-flex w-full items-center justify-center gap-2 rounded-md border border-primary px-4 py-2 text-sm font-semibold text-primary transition hover:bg-primary/10 disabled:opacity-50">
                        <x-ri-shopping-cart-2-line class="size-4" /> Sepete ekle
                    </button>
                </div>
            @endif
        </div>
    </div>
</div>
