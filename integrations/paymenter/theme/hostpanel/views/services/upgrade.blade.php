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
    // paket düşürme talep olarak alınır: iade yok, geçiş dönem sonunda (expires_at) otomatik
    $hpDonemSonu = $service->expires_at ? \Carbon\Carbon::parse($service->expires_at) : null;
    $hpSeciliYon = $hpVar && $upgradeProduct && ($upgradeProduct->id != $service->product->id || $step > 1)
        ? $hpSinif::paketYonu($service, $upgradeProduct, $step > 1 ? (array) $configOptions : []) : null;
    $hpTalepMod = $hpVar && $hpSeciliYon === 'dusur' && $hpDonemSonu;
    $hpAzalt = $hpTalepMod && $upgradeProduct->id == $service->product->id; // aynı pakette ek özellik azaltma
    // "Web sitesini sil ve paketi değiştir": siteler silinirse pakete sığıyorsa sunulur
    $hpSilSonra = $hpVar && $hpSecili && !$hpSecili['uygun'] && ($hpSecili['site_sil'] ?? 0) > 0
        ? $hpSinif::paketKontrol($service, $upgradeProduct, $step > 1 ? (array) $configOptions : [], $hpSecili['siteler']) : null;
    $hpSilMod = $hpSilSonra && $hpSilSonra['uygun'] && $service->status === 'active';
    $hpSilHepsi = $hpSilMod && $hpSecili['site_sil'] >= count($hpSecili['siteler']);
    $hpSilSecili = $hpSilHepsi ? $hpSecili['siteler'] : array_values(array_intersect((array) session('hp_silinecek.' . $service->id, []), $hpSecili['siteler'] ?? []));
    $hpAdim = $upgradeProduct && $upgradeProduct->upgradableConfigOptions()->count() > 0 && $step == 1 ? 'nextStep' : 'doUpgrade';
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


    @php
        // Paket kartındaki özellik kutucukları: [etiket, değer, kullanılan metni, doluluk %]
        $hpOran = fn ($k, $l) => $l > 0 ? round($k / $l * 100) : null;
        $hpOzellik = function ($pk, $kul) use ($hpBoyut, $hpOran) {
            if (!$pk) { return []; }
            $webVar = in_array('web', (array) ($pk['services'] ?? ['web', 'mail']), true);
            $postaVar = in_array('mail', (array) ($pk['services'] ?? ['web', 'mail']), true);
            $t = [];
            if ($webVar) {
                $ortak = !$pk['mail_mb'];
                $kul_mb = $kul ? ($ortak ? $kul['web_mb'] + $kul['posta_mb'] : $kul['web_mb']) : null;
                $t[] = [$ortak ? 'Disk alanı' : 'Web disk', $pk['disk_mb'] ? $hpBoyut($pk['disk_mb']) : 'Sınırsız', $kul ? $hpBoyut($kul_mb) . ' kullanılıyor' : null, $kul ? $hpOran($kul_mb, $pk['disk_mb']) : null];
                if (!$ortak) {
                    $t[] = ['E-posta disk', $hpBoyut($pk['mail_mb']), $kul ? $hpBoyut($kul['posta_mb']) . ' kullanılıyor' : null, $kul ? $hpOran($kul['posta_mb'], $pk['mail_mb']) : null];
                }
                $t[] = ['Web sitesi', $pk['max_sites'] ?: 'Sınırsız', $kul ? $kul['site'] . ' site var' : null, $kul ? $hpOran($kul['site'], $pk['max_sites']) : null];
                $t[] = ['Veritabanı', ($pk['max_dbs'] ?? 0) ?: 'Sınırsız', $kul ? ($kul['db'] ?? 0) . ' veritabanı var' : null, $kul ? $hpOran($kul['db'] ?? 0, $pk['max_dbs'] ?? 0) : null];
                $t[] = ['FTP hesabı', ($pk['max_ftp'] ?? 0) ?: 'Sınırsız', $kul ? ($kul['ftp'] ?? 0) . ' hesap var' : null, $kul ? $hpOran($kul['ftp'] ?? 0, $pk['max_ftp'] ?? 0) : null];
            } else {
                $t[] = ['E-posta alanı', $pk['disk_mb'] ? $hpBoyut($pk['disk_mb']) : 'Sınırsız', $kul ? $hpBoyut($kul['posta_mb']) . ' kullanılıyor' : null, $kul ? $hpOran($kul['posta_mb'], $pk['disk_mb']) : null];
            }
            if ($postaVar) {
                $t[] = ['Posta kutusu', $pk['max_mailboxes'] ?: 'Sınırsız', $kul ? $kul['kutu'] . ' kutu var' : null, $kul ? $hpOran($kul['kutu'], $pk['max_mailboxes']) : null];
                if (!empty($pk['mailbox_mb'])) {
                    $t[] = ['Kutu başı kota', $hpBoyut($pk['mailbox_mb']), null, null];
                }
            }
            return $t;
        };
        $hpTurAdi = function ($pk) {
            if (!$pk) { return null; }
            $s = (array) ($pk['services'] ?? ['web', 'mail']);
            return in_array('web', $s, true) ? (in_array('mail', $s, true) ? 'Web + E-posta' : 'Web hosting') : 'E-posta paketi';
        };
        $hpFiyat = function ($urun) use ($service) {
            if ($service->plan->type != 'recurring') {
                return [(string) $urun->price(null, null, null, $service->currency_code), 'tek seferlik'];
            }
            $per = $service->plan->billing_period;
            return [(string) $urun->price(null, $per, $service->plan->billing_unit, $service->currency_code),
                '/ ' . ($per > 1 ? $per . ' ' : '') . mb_strtolower(trans_choice(__('services.billing_cycles.' . $service->plan->billing_unit), $per))];
        };
        $hpKartlar = $step == 1 ? collect([$service->product])->concat($hpListe) : collect();
        $hpKulWeb = $hpKul && (in_array('web', (array) $hpKul['services'], true) || $hpKul['site'] > 0);
    @endphp

    @if($hpKul)
    <div class="mt-4 rounded-xl border border-neutral bg-background-secondary p-4">
        <div class="flex flex-wrap items-center gap-2 text-sm">
            <span class="inline-flex items-center gap-1.5 font-semibold me-1"><x-ri-pie-chart-2-line class="size-4 text-primary" /> Şu anki kullanımınız</span>
            @if($hpKulWeb)
            <span class="rounded-full bg-background px-3 py-1 border border-neutral">Web <b>{{ $hpBoyut($hpKul['web_mb']) }}</b></span>
            @endif
            <span class="rounded-full bg-background px-3 py-1 border border-neutral">E-posta <b>{{ $hpBoyut($hpKul['posta_mb']) }}</b></span>
            @if($hpKulWeb)
            <span class="rounded-full bg-background px-3 py-1 border border-neutral"><b>{{ $hpKul['site'] }}</b> site</span>
            @endif
            <span class="rounded-full bg-background px-3 py-1 border border-neutral"><b>{{ $hpKul['kutu'] }}</b> posta kutusu</span>
        </div>
        <p class="mt-2 text-sm text-base/70">Paket değişikliğinde siteleriniz, veritabanlarınız ve e-postalarınız korunur. Kullanımınız seçtiğiniz pakete sığmıyorsa geçiş yapılmaz ve ne kadar yer açmanız gerektiği gösterilir.</p>
    </div>
    @endif

    <div class="grid grid-cols-1 lg:grid-cols-3 gap-6 mt-4">
        <div class="grid md:grid-cols-2 gap-5 lg:col-span-2 content-start items-start">
            @if($step == 1)
            @foreach ($hpKartlar as $product)
            @php
                $hpBu = $product->id == $service->product->id;
                $hpK = $hpBu ? ($hpMevcut ?? $hpKontrol($product)) : $hpKontrol($product);
                $hpSecildi = $upgrade == $product->id;
                [$hpTutar, $hpDonem] = $hpFiyat($product);
                $hpTur = $hpTurAdi($hpK['paket'] ?? null);
            @endphp
            <div wire:key="hp-kart-{{ $product->id }}">
                <input type="radio" name="upgrade" value="{{ $product->id }}" wire:model.live="upgrade"
                    class="hidden peer" id="product-{{ $product->id }}">
                <label for="product-{{ $product->id }}" x-data="{ acik: false }"
                    class="group relative flex flex-col gap-4 cursor-pointer rounded-xl border bg-background-secondary p-5 transition hover:border-primary/60 hover:shadow-lg
                        {{ $hpSecildi ? 'border-primary ring-2 ring-primary/30' : 'border-neutral' }}">
                    <div class="flex items-start justify-between gap-3">
                        <div class="min-w-0">
                            <div class="flex flex-wrap gap-1.5 mb-2">
                                @if($hpBu)
                                <span class="rounded-full bg-primary/15 text-primary px-2.5 py-0.5 text-xs font-semibold">{{ __('services.current_plan') }}</span>
                                @elseif($hpSecildi)
                                <span class="rounded-full bg-primary text-white px-2.5 py-0.5 text-xs font-semibold">{{ __('services.new_plan') }}</span>
                                @endif
                                @if(!$hpBu && $hpK['yon'] === 'yukselt')
                                <span class="inline-flex items-center gap-1 rounded-full bg-green-500/15 text-green-600 dark:text-green-400 px-2.5 py-0.5 text-xs font-semibold"><x-ri-arrow-up-line class="size-3" /> Yükseltme</span>
                                @elseif(!$hpBu && $hpK['yon'] === 'dusur')
                                <span class="inline-flex items-center gap-1 rounded-full bg-amber-500/15 text-amber-600 dark:text-amber-400 px-2.5 py-0.5 text-xs font-semibold"><x-ri-arrow-down-line class="size-3" /> Düşürme</span>
                                @endif
                                @if($hpTur)
                                <span class="rounded-full border border-neutral px-2.5 py-0.5 text-xs text-base/70">{{ $hpTur }}</span>
                                @endif
                            </div>
                            <h2 class="text-xl font-bold leading-tight">{{ $product->name }}</h2>
                        </div>
                        <span class="mt-1 flex size-6 shrink-0 items-center justify-center rounded-full border-2 {{ $hpSecildi ? 'border-primary bg-primary text-white' : 'border-neutral' }}">
                            @if($hpSecildi)<x-ri-check-line class="size-4" />@endif
                        </span>
                    </div>

                    <div>
                        <span class="text-2xl font-bold">{{ $hpTutar }}</span>
                        <span class="text-sm text-base/60">{{ $hpDonem }}</span>
                    </div>

                    @php $hpTiles = $hpOzellik($hpK['paket'] ?? null, $hpK['kullanim'] ?? $hpKul); @endphp
                    @if($hpTiles)
                    <div class="grid grid-cols-2 xl:grid-cols-3 gap-2">
                        @foreach($hpTiles as [$hpEt, $hpDeg, $hpKulMetin, $hpYuzde])
                        <div class="rounded-lg border border-neutral bg-background p-2.5">
                            <div class="text-xs text-base/60">{{ $hpEt }}</div>
                            <div class="font-semibold">{{ $hpDeg }}</div>
                            @if($hpKulMetin)
                            <div class="mt-1 text-xs text-base/60">{{ $hpKulMetin }}</div>
                            @if($hpYuzde !== null)
                            <div class="mt-1 h-1.5 rounded-full bg-neutral/60 overflow-hidden">
                                <div class="h-full rounded-full {{ $hpYuzde > 100 ? 'bg-red-500' : ($hpYuzde >= 80 ? 'bg-amber-500' : 'bg-green-500') }}" style="width: {{ max(2, min(100, $hpYuzde)) }}%"></div>
                            </div>
                            @endif
                            @endif
                        </div>
                        @endforeach
                    </div>
                    @endif

                    @if(!$hpBu)
                    @if(!$hpK['uygun'])
                    @php $hpSadeceSite = ($hpK['site_sil'] ?? 0) > 0 && count($hpK['sorunlar']) === 1; @endphp
                    <div class="rounded-lg border p-3 text-sm {{ $hpSadeceSite ? 'border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-200' : 'border-red-500/40 bg-red-500/10 text-red-700 dark:text-red-300' }}">
                        <p class="flex items-center gap-1.5 font-semibold"><x-ri-error-warning-line class="size-4" /> {{ $hpSadeceSite ? 'Bu pakete geçerken site silinmeli' : 'Bu pakete şu an geçemezsiniz' }}</p>
                        <ul class="mt-1 list-disc ps-5">@foreach($hpK['sorunlar'] as $m)<li>{{ $m }}</li>@endforeach</ul>
                        @if(($hpK['site_sil'] ?? 0) > 0)<p class="mt-1">Bu paketi seçerseniz özet bölümündeki "Web sitesini sil ve paketi değiştir" düğmesiyle geçebilirsiniz.</p>@endif
                    </div>
                    @endif
                    @if($hpK['yon'] === 'dusur' && $hpDonemSonu)
                    <p class="flex items-start gap-1.5 text-sm text-base/70">
                        <x-ri-calendar-schedule-line class="size-4 shrink-0 mt-0.5 text-primary" /> Geçiş dönem sonunda: {{ $hpDonemSonu->translatedFormat('d F Y') }}</p>
                    @endif
                    @if($hpK['uygun'] && $hpK['kullanim'])
                    <p class="flex items-center gap-1.5 text-sm font-medium text-green-600 dark:text-green-400"><x-ri-checkbox-circle-line class="size-4" /> Kullanımınız bu pakete sığıyor</p>
                    @endif
                    @endif

                    @if(trim(strip_tags((string) $product->description)) !== '')
                    <div class="mt-auto border-t border-neutral pt-3">
                        <button type="button" @click.prevent.stop="acik = !acik" :aria-expanded="acik"
                            class="inline-flex items-center gap-1.5 text-sm font-semibold text-primary hover:underline">
                            <x-ri-list-check-2 class="size-4" />
                            <span x-text="acik ? 'Özellikleri gizle' : 'Özellikleri göster'">Özellikleri göster</span>
                            <x-ri-arrow-down-s-line class="size-4 transition-transform" ::class="acik && 'rotate-180'" />
                        </button>
                        <article x-show="acik" x-cloak x-transition.opacity.duration.150ms class="prose prose-sm dark:prose-invert mt-3 max-w-none prose-p:my-1 prose-ul:my-1 prose-li:my-0 prose-headings:mt-3 prose-headings:mb-1">
                            {!! $product->description !!}
                        </article>
                    </div>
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
                                {{ ($showPriceTag && $configOptionValue->price(billing_period: $service->plan->billing_period, billing_unit: $service->plan->billing_unit)->available) ? ' - ' . $configOptionValue->price(billing_period: $service->plan->billing_period, billing_unit: $service->plan->billing_unit) : '' }}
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
                                    {{ ($showPriceTag && $configOptionValue->price(billing_period: $service->plan->billing_period, billing_unit: $service->plan->billing_unit)->available) ? ' - ' . $configOptionValue->price(billing_period: $service->plan->billing_period, billing_unit: $service->plan->billing_unit) : '' }}
                                </label>
                            </div>
                        @endforeach
                    @endif
                </x-form.configoption>
                @endforeach
            </div>
            @endif
        </div>
        <div class="flex flex-col gap-2 w-full lg:col-span-1 bg-background-secondary border border-neutral p-5 rounded-xl h-fit lg:sticky lg:top-24">
            <h4 class="text-lg font-semibold">{{ __('services.upgrade_summary') }}:</h4>

            <div class="flex items-center justify-between gap-3 text-sm border-b border-neutral/60 py-1.5">
                <span class="text-base/70">{{ __('services.current_plan') }}:</span>
                <span class="font-semibold text-end">{{ $service->product->name }}</span>
            </div>
            @if($upgrade != $service->product->id)
            <div class="flex items-center justify-between gap-3 text-sm border-b border-neutral/60 py-1.5">
                <span class="text-base/70">{{ __('services.new_plan') }}:</span>
                <span class="font-semibold text-end">{{ $upgradeProduct ? $upgradeProduct->name : __('general.select_plan') }}</span>
            </div>
            @endif

            {{--  Total today --}}
            <div class="flex items-center justify-between gap-3 text-sm border-b border-neutral/60 py-1.5">
                <span class="text-base/70">{{ __('services.total_today') }}:</span>
                <span class="font-semibold text-end">{{ $hpTalepMod ? '0,00 ' . $service->currency_code : $this->totalToday() }}</span>
            </div>

            @if($hpTalepMod)
            <div class="rounded-lg border border-primary/40 bg-primary/10 p-3 text-sm">
                <p class="flex items-center gap-1.5 font-semibold"><x-ri-calendar-schedule-line class="size-4 text-primary" /> {{ $hpAzalt ? 'Özellik azaltma talebi' : 'Paket düşürme talebi' }}</p>
                <ul class="mt-1 list-disc ps-5 text-base/80">
                    <li>Geçiş hemen yapılmaz; mevcut döneminiz bittiğinde <b>{{ $hpDonemSonu->translatedFormat('d F Y') }}</b> tarihinde otomatik yapılır. O güne kadar mevcut paketinizi kullanırsınız.</li>
                    <li>Bugün ödeme veya iade yoktur. Yenileme faturanız yeni {{ $hpAzalt ? 'seçiminizin' : 'paketin' }} fiyatıyla düzenlenir.</li>
                    <li>Talebinizi geçiş tarihine kadar hizmet sayfasından iptal edebilirsiniz.</li>
                </ul>
            </div>
            @endif
            @if($hpSilMod)
            <div x-data="{ secili: @js($hpSilSecili), gerek: {{ (int) $hpSecili['site_sil'] }} }" class="flex flex-col gap-3">
                <div class="rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-sm text-red-700 dark:text-red-300">
                    <p class="flex items-center gap-1.5 font-semibold"><x-ri-delete-bin-line class="size-4" />
                        {{ $hpSilHepsi ? 'Bu pakete geçerken web siteniz silinir' : 'Bu paket için en az ' . $hpSecili['site_sil'] . ' site silinmeli; silinecek siteyi seçin' }}</p>
                    <div class="mt-2 flex flex-col gap-1.5">
                        @foreach($hpSecili['siteler'] as $hpSite)
                        <label class="flex items-center gap-2 rounded-md bg-background/60 px-2.5 py-1.5 text-base {{ $hpSilHepsi ? '' : 'cursor-pointer' }}">
                            <input type="checkbox" value="{{ $hpSite }}" x-model="secili" @disabled($hpSilHepsi) class="accent-red-600 size-4">
                            <span class="font-semibold">{{ $hpSite }}</span>
                        </label>
                        @endforeach
                    </div>
                    <ul class="mt-2 list-disc ps-5 text-xs">
                        @if($hpTalepMod)
                        <li>Siteniz şimdi silinmez; {{ $hpDonemSonu->translatedFormat('d F Y') }} tarihinde paket geçişiyle birlikte silinir. Talebi iptal ederseniz siteniz yerinde kalır.</li>
                        @else
                        <li>Siteniz şimdi silinmez; yalnızca paket değişikliği uygulandığında silinir. Ödeme gerekiyorsa ödeme yapıldıktan sonra silinir, vazgeçerseniz siteniz yerinde kalır.</li>
                        @endif
                        <li>Sitenin dosyaları, veritabanları ve kota payı kaldırılır. E-postalarınız etkilenmez.</li>
                        <li>Önemli dosya ve veritabanlarınızı önce Hostpanel'den indirin.</li>
                    </ul>
                </div>
                <button type="button" :disabled="secili.length < gerek"
                    x-on:click="if (confirm({{ $hpTalepMod ? "'Paket düşürme talebi oluşturulacak. ' + secili.join(', ') + ' sitesi " . $hpDonemSonu->translatedFormat('d F Y') . " tarihinde paket geçişiyle birlikte silinecek. Devam edilsin mi?'" : "'Seçilen site(ler) (' + secili.join(', ') + ') silinecek ve paketiniz " . addslashes($upgradeProduct->name) . " olarak değiştirilecek. Bu işlem geri alınamaz. Devam edilsin mi?'" }})) $wire.call('{{ $hpAdim }}', secili)"
                    class="flex items-center justify-center gap-2 w-full rounded-md bg-red-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-red-700 disabled:cursor-not-allowed disabled:opacity-50">
                    <x-ri-delete-bin-line class="size-4" wire:loading.remove wire:target="{{ $hpAdim }}" />
                    <span wire:loading.remove wire:target="{{ $hpAdim }}">{{ $hpAdim === 'nextStep' ? 'Web sitesini sil ve devam et' : ($hpTalepMod ? 'Web sitesini sil ve düşürme talebi oluştur' : 'Web sitesini sil ve paketi değiştir') }}</span>
                    <span wire:loading wire:target="{{ $hpAdim }}">İşleniyor…</span>
                </button>
            </div>
            @else
            @if($hpSecili && !$hpSecili['uygun'])
            <div class="rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-sm text-red-700 dark:text-red-300">
                <p class="font-semibold">Bu pakete geçmek için:</p>
                <ul class="list-disc ps-5">@foreach($hpSecili['sorunlar'] as $m)<li>{{ $m }}</li>@endforeach</ul>
            </div>
            @endif
            <div class="flex flex-row justify-end gap-2 mt-2">
                <x-button.primary class="h-fit" :disabled="$hpSecili && !$hpSecili['uygun']" :wire:click="$hpAdim">
                    {{-- If the next upgradeProduct supports config upgrades, show those --}}
                    @if($hpAdim === 'nextStep')
                        <span>{{ __('services.next_step') }}</span>
                    @elseif($hpTalepMod)
                        <span>{{ $hpAzalt ? 'Özellik azaltma talebi oluştur' : 'Paket düşürme talebi oluştur' }}</span>
                    @else
                        <span>{{ $hpMod === 'ozellik' ? 'Özellikleri değiştir' : __('services.upgrade') }}</span>
                    @endif
                </x-button.primary>
            </div>
            @endif
        </div>
    </div>
</div>