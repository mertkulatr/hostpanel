@php
    $hpSinif = \Paymenter\Extensions\Servers\Hostpanel\Hostpanel::class;
    $hpVar = class_exists($hpSinif);
    $hpKontrol = fn ($urun) => $hpVar ? $hpSinif::paketKontrol($service, $urun) : ['uygun' => true, 'sorunlar' => [], 'kullanim' => null, 'paket' => null, 'yon' => null];
    $hpSecili = $upgradeProduct && $upgradeProduct->id != $service->product->id ? $hpKontrol($upgradeProduct) : null;
    $hpMevcut = $hpVar ? $hpSinif::paketKontrol($service, $service->product) : null;
    $hpKul = $hpMevcut['kullanim'] ?? null;
    $hpBoyut = fn ($mb) => $hpVar ? $hpSinif::boyut($mb) : round($mb) . ' MB';
    $hpMod = $hpVar ? $hpSinif::yukseltmeModu($service) : null;
    $hpBaslik = ['yukselt' => 'Paket yükseltme', 'dusur' => 'Paket düşürme', 'ozellik' => 'Mevcut paketin özelliklerini değiştir'][$hpMod] ?? null;
    $hpListe = $service->productUpgrades()->filter(fn ($p) => !in_array($hpMod, ['yukselt', 'dusur'], true) || !$hpVar || $hpSinif::paketYonu($service, $p) === $hpMod);
    // özellik adımında seçilen değerlerle sığma kontrolü
    $hpOzK = $hpVar && $step > 1 && $upgradeProduct ? $hpSinif::paketKontrol($service, $upgradeProduct, (array) $configOptions) : null;
    if ($hpOzK && !$hpOzK['uygun']) { $hpSecili = $hpOzK; }
@endphp
<div class="container mt-8 sm:mt-14">
    <a href="{{ route('services.show', $service) }}" wire:navigate class="text-sm text-base/70 hover:underline">← {{ $service->product->name }}</a>
    <h1 class="text-xl sm:text-2xl font-bold">
        {{ $hpBaslik ?? __('services.upgrade_service', ['service' => $service->product->name]) }}
    </h1>

    <h2 class="text-lg font-semibold mt-4">
        @if($step == 1)
            {{ $hpMod === 'dusur' ? 'Geçmek istediğiniz küçük paketi seçin' : ($hpMod === 'yukselt' ? 'Geçmek istediğiniz büyük paketi seçin' : __('services.upgrade_choose_product')) }}
        @else
            {{ $hpMod === 'ozellik' ? 'Disk alanı, posta kutusu sayısı gibi özellikleri seçin. Ücret farkı ödenmemiş faturanıza eklenir, yoksa yeni proforma fatura oluşturulur; ödeme yapılınca paketiniz güncellenir.' : __('services.upgrade_choose_config') }}
        @endif
    </h2>


    @if($hpKul)
    <div class="mt-3 rounded-lg border border-neutral bg-background-secondary p-3 text-sm">
        <span class="font-semibold">Şu anki kullanımınız:</span>
        <span class="whitespace-nowrap">Web {{ $hpBoyut($hpKul['web_mb']) }}</span> ·
        <span class="whitespace-nowrap">E-posta {{ $hpBoyut($hpKul['posta_mb']) }}</span> ·
        <span class="whitespace-nowrap">{{ $hpKul['site'] }} site</span> ·
        <span class="whitespace-nowrap">{{ $hpKul['kutu'] }} posta kutusu</span>
        <p class="mt-1 text-base/70">Paket değişikliğinde siteleriniz, veritabanlarınız ve e-postalarınız korunur. Kullanımınız seçtiğiniz pakete sığmıyorsa geçiş yapılmaz ve ne kadar yer açmanız gerektiği gösterilir.</p>
    </div>
    @endif

    <div class="grid grid-cols-1 lg:grid-cols-3 gap-6 mt-2">
        <div class="grid md:grid-cols-2 gap-6 lg:col-span-2">
            @if($step == 1)
            {{-- Show current product, we also allow config upgrades so they can use that --}}
            <div>
                <input type="radio" name="upgrade" value="{{ $service->product->id }}" wire:model.live="upgrade"
                    class="hidden peer" id="product-{{ $service->product->id }}">
                <label for="product-{{ $service->product->id }}"
                    class="flex flex-col cursor-pointer bg-background-secondary hover:bg-background-secondary/80 border border-neutral peer-checked:border-secondary p-4 rounded-lg">
                    <div
                        class="rounded-full border border-background rounded-selector inline-flex items-center justify-center gap-2 align-middle bg-primary/60 w-fit px-2 py-0.5">
                        <p class="">{{ __('services.current_plan') }}</p>
                    </div>
                    @if(theme('small_images', false))
                    <div class="flex gap-x-3 items-center">
                        @endif
                        @if ($service->product->image)
                        <img src="{{ Storage::url($service->product->image) }}" alt="{{ $service->product->name }}"
                            class="rounded-md {{ theme('small_images', false) ? 'w-14 h-fit' : 'w-full object-cover object-center' }}">
                        @endif
                        <h2 class="text-xl font-bold">{{ $service->product->name }}</h2>
                        @if(theme('small_images', false))
                    </div>
                    @endif
                    <article class="prose dark:prose-invert">
                        {!! $service->product->description !!}
                    </article>
                    <h3 class="text-lg font-semibold mb-2">
                        @if($service->plan->type == 'recurring')
                        {{ __('services.price_every_period', [
                            'price' => $service->product->price(null, $service->plan->billing_period, $service->plan->billing_unit,
                            $service->currency_code),
                            'period' => $service->plan->billing_period > 1 ? $service->plan->billing_period : '',
                            'unit' => strtolower(trans_choice(__('services.billing_cycles.' . $service->plan->billing_unit), $service->plan->billing_period))
                        ]) }}
                        @else 
                        {{ __('services.price_one_time', [
                            'price' => $service->product->price(null, null, null, $service->currency_code),
                        ]) }}
                        @endif

                    </h3>
                </label>
            </div>
            @foreach ($hpListe as $product)
            <div>
                <input type="radio" name="upgrade" value="{{ $product->id }}" wire:model.live="upgrade"
                    class="hidden peer" id="product-{{ $product->id }}">
                <label for="product-{{ $product->id }}"
                    class="flex flex-col cursor-pointer bg-background-secondary hover:bg-background-secondary/80 border border-neutral peer-checked:border-secondary p-4 rounded-lg">
                    @if($upgrade == $product->id)
                    <div
                        class="rounded-full border border-background rounded-selector inline-flex items-center justify-center gap-2 align-middle bg-primary w-fit px-2 py-0.5">
                        <p class="">{{ __('services.new_plan') }}</p>
                    </div>
                    @endif
                    @if(theme('small_images', false))
                    <div class="flex gap-x-3 items-center">
                        @endif
                        @if ($product->image)
                        <img src="{{ Storage::url($product->image) }}" alt="{{ $product->name }}"
                            class="rounded-md {{ theme('small_images', false) ? 'w-14 h-fit' : 'w-full object-cover object-center' }}">
                        @endif
                        <h2 class="text-xl font-bold">{{ $product->name }}</h2>
                        @if(theme('small_images', false))
                    </div>
                    @endif
                    <article class="prose dark:prose-invert">
                        {!! $product->description !!}
                    </article>
                    <h3 class="text-lg font-semibold mb-2">
                        @if($service->plan->type == 'recurring')
                        {{ __('services.price_every_period', [
                            'price' => $product->price(null, $service->plan->billing_period, $service->plan->billing_unit,
                            $service->currency_code),
                            'period' => $service->plan->billing_period > 1 ? $service->plan->billing_period : '',
                            'unit' => trans_choice(__('services.billing_cycles.' . $service->plan->billing_unit), $service->plan->billing_period)
                        ]) }}
                        @else 
                        {{ __('services.price_one_time', [
                            'price' => $product->price(null, null, null, $service->currency_code),
                        ]) }}
                        @endif
                    </h3>
                    @php $hpK = $hpKontrol($product); @endphp
                    @if($hpK['yon'] === 'yukselt')<span class="text-xs font-semibold text-green-600 dark:text-green-400">Yükseltme</span>@elseif($hpK['yon'] === 'dusur')<span class="text-xs font-semibold text-amber-600 dark:text-amber-400">Düşürme</span>@endif
                    @if($hpK['paket'])
                    <p class="text-sm text-base/70">
                        {{ $hpK['paket']['disk_mb'] ? $hpBoyut($hpK['paket']['disk_mb']) : 'Sınırsız' }} web
                        @if($hpK['paket']['mail_mb']) · {{ $hpBoyut($hpK['paket']['mail_mb']) }} e-posta @endif
                        · {{ $hpK['paket']['max_sites'] ?: 'sınırsız' }} site · {{ $hpK['paket']['max_mailboxes'] ?: 'sınırsız' }} posta kutusu
                    </p>
                    @endif
                    @if(!$hpK['uygun'])
                    <div class="mt-2 rounded-md border border-red-500/40 bg-red-500/10 p-2 text-sm text-red-700 dark:text-red-300">
                        <p class="font-semibold">Bu pakete şu an geçemezsiniz:</p>
                        <ul class="list-disc ps-5">@foreach($hpK['sorunlar'] as $m)<li>{{ $m }}</li>@endforeach</ul>
                        @if(($hpK['site_sil'] ?? 0) > 0)<p class="mt-1">Bu paketi seçerseniz özet bölümünden "Web sitesini sil" ile siteyi kaldırıp geçişe devam edebilirsiniz.</p>@endif
                    </div>
                    @elseif($hpK['kullanim'])
                    <p class="mt-2 text-sm text-green-700 dark:text-green-400">Kullanımınız bu pakete sığıyor.</p>
                    @endif
                </label>
            </div>
            @endforeach
            @if($hpListe->isEmpty())
            <div class="rounded-lg border border-neutral bg-background-secondary p-4 text-sm md:col-span-2">
                {{ $hpMod === 'dusur' ? 'Bu hizmet için daha küçük bir paket tanımlanmamış.' : ($hpMod === 'yukselt' ? 'Bu hizmet için daha büyük bir paket tanımlanmamış.' : 'Bu hizmet için geçilebilecek başka paket tanımlanmamış.') }}
                Paket değişikliği için destek talebi açabilirsiniz.</div>
            @endif
            @else
            <div class="md:col-span-2 flex flex-col gap-4">
                @foreach ($upgradeProduct->upgradableConfigOptions as $configOption)
                @php
                    $showPriceTag = $configOption->children->filter(fn ($value) => !$value->price(billing_period: $service->plan->billing_period, billing_unit: $service->plan->billing_unit)->is_free)->count() > 0;
                @endphp
                <x-form.configoption :config="$configOption" :name="'configOptions.' . $configOption->id" :showPriceTag="$showPriceTag" :plan="$service->plan">
                    {{-- If the config option is a select, show the options --}}
                    @if ($configOption->type == 'select')
                        @foreach ($configOption->children as $configOptionValue)
                            <option value="{{ $configOptionValue->id }}">
                                {{ $configOptionValue->name }}
                                {{ ($showPriceTag && $configOptionValue->price(billing_period: $service->billing_period, billing_unit: $service->billing_unit)->available) ? ' - ' . $configOptionValue->price(billing_period: $service->billing_period, billing_unit: $service->billing_unit) : '' }}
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
                                    {{ ($showPriceTag && $configOptionValue->price(billing_period: $service->billing_period, billing_unit: $service->billing_unit)->available) ? ' - ' . $configOptionValue->price(billing_period: $service->billing_period, billing_unit: $service->billing_unit) : '' }}
                                </label>
                            </div>
                        @endforeach
                    @endif
                </x-form.configoption>
                @endforeach
            </div>
            @endif
        </div>
        <div class="flex flex-col gap-2 w-full lg:col-span-1 bg-background-secondary p-3 rounded-md h-fit">
            <h4 class="text-lg font-semibold">{{ __('services.upgrade_summary') }}:</h4>

            <div class="flex items-center text-base">
                <span class="mr-2">{{ __('services.current_plan') }}:</span>
                <span class="text-base/50">{{ $service->product->name }}</span>
            </div>
            @if($upgrade != $service->product->id)
            <div class="flex items-center text-base">
                <span class="mr-2">{{ __('services.new_plan') }}:</span>
                <span class="text-base/50">{{ $upgradeProduct ? $upgradeProduct->name : __('general.select_plan') }}</span>
            </div>
            @endif

            {{--  Total today --}}
            <div class="flex items-center text-base">
                <span class="mr-2">{{ __('services.total_today') }}:</span>
                <span class="text-base/50">{{ $this->totalToday() }}</span>
            </div>

            @if($hpSecili && !$hpSecili['uygun'])
            <div class="rounded-md border border-red-500/40 bg-red-500/10 p-2 text-sm text-red-700 dark:text-red-300">
                <p class="font-semibold">Bu pakete geçmek için:</p>
                <ul class="list-disc ps-5">@foreach($hpSecili['sorunlar'] as $m)<li>{{ $m }}</li>@endforeach</ul>
            </div>
            @if(($hpSecili['site_sil'] ?? 0) > 0 && $service->status === 'active')
            <div class="rounded-md border border-neutral bg-background p-2 text-sm">
                <p class="font-semibold">{{ $hpSecili['site_sil'] >= count($hpSecili['siteler']) ? 'Geçiş için bu sitenin silinmesi gerekiyor' : 'Geçiş için en az ' . $hpSecili['site_sil'] . ' site silinmeli' }}</p>
                <p class="text-base/70">Silmeden önce önemli dosyalarınızı ve veritabanlarınızı Hostpanel'den indirin. Site silinince sayfa yenilenir ve paket değişikliğine devam edebilirsiniz.</p>
                @foreach($hpSecili['siteler'] as $hpSite)
                    <livewire:hostpanel.site-sil :service-id="$service->id" :domain="$hpSite" :key="'hp-ss-' . $service->id . '-' . $hpSite" />
                @endforeach
            </div>
            @endif
            @endif
            <div class="flex flex-row justify-end gap-2 mt-2">
                <x-button.primary class="h-fit" :disabled="$hpSecili && !$hpSecili['uygun']" :wire:click="($upgradeProduct->upgradableConfigOptions()->count() > 0 && $step == 1)? 'nextStep' : 'doUpgrade'">
                    {{-- If the next upgradeProduct supports config upgrades, show those --}}
                    @if($upgradeProduct && $upgradeProduct->upgradableConfigOptions()->count() > 0 && $step == 1)
                        <span>{{ __('services.next_step') }}</span>
                    @else
                        <span>{{ __('services.upgrade') }}</span>
                    @endif
                </x-button.primary>
            </div>
        </div>
    </div>
</div>