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
        @php $hpSecenekVar = $product->availablePlans()->count() > 1 || $product->configOptions->count() || count($this->getCheckoutConfig()); @endphp
        @if ($hpSecenekVar)
        <div class="hp-card flex flex-col gap-4 p-6">
            @if ($product->availablePlans()->count() > 1)
                <x-form.select wire:model.live="plan_id" name="plan_id" :label="__('general.select_plan')">
                    @foreach ($product->availablePlans() as $availablePlan)
                        <option value="{{ $availablePlan->id }}">
                            {{ $availablePlan->name }} -
                            {{ $availablePlan->price()->formatted->price }}
                            @if ($availablePlan->price()->has_setup_fee)
                                + {{ $availablePlan->price()->formatted->setup_fee }} {{ __('product.setup_fee') }}
                            @endif
                        </option>
                    @endforeach
                </x-form.select>
            @endif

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
        @endif

        <div class="hp-card flex flex-col gap-2 p-6">
            <h2 class="mb-2 text-2xl font-semibold">
                {{ __('product.order_summary') }}
            </h2>
            @if ($total->total_tax > 0)
                <div class="font-semibold flex justify-between">
                    <h4>{{ __('invoices.subtotal') }}:</h4> {{ $total->format($total->subtotal) }}
                </div>
                <div class="font-semibold flex justify-between">
                    <h4>{{ \App\Classes\Settings::tax()->name }} ({{ \App\Classes\Settings::tax()->rate }}%):</h4> {{ $total->formatted->total_tax }}
                </div>
            @endif
            <div class="text-lg font-semibold flex justify-between">
                <h4>{{ __('product.total_today') }}:</h4> {{ $total }}
            </div>
            @if ($total->setup_fee > 0 && $plan->type == 'recurring')
                <div class="font-semibold flex justify-between">
                    <h4>{{ __('product.then_after_x', ['time' => $plan->billing_period . ' ' . trans_choice(__('services.billing_cycles.' . $plan->billing_unit), $plan->billing_period)]) }}:
                    </h4> {{ $total->format($total->price) }}
                </div>
            @endif
            @if (($product->stock > 0 || !$product->stock) && $product->price()->available)
                <div class="mt-2">
                    <x-button.primary wire:click="checkout" wire:loading.attr="disabled">
                        <x-loading target="checkout" />
                        <div wire:loading.remove wire:target="checkout">
                            {{ __('product.checkout') }}
                        </div>
                    </x-button.primary>
                </div>
            @endif
        </div>
    </div>
</div>
