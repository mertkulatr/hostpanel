@php
    // Hostpanel hizmetlerinde: Hizmet detayları / Alan adı / İşlemler kutuları ve paket düğmeleri
    $hpSinif = \Paymenter\Extensions\Servers\Hostpanel\Hostpanel::class;
    $hpUrun = class_exists($hpSinif) && $service->product->server?->extension === 'Hostpanel';
    $hpOz = $service->properties->pluck('value', 'key');
    $hpAlan = $hpOz['domain'] ?? null;
    $hpKullanici = $hpOz['hostpanel_username'] ?? null;
    $hpBekleyenYukseltme = $service->upgrade()->where('status', 'pending')->exists();
    $hpYonler = ['yukselt' => 0, 'dusur' => 0];
    if ($hpUrun && $service->status == 'active') {
        foreach ($service->productUpgrades() as $hpP) {
            $hpY = $hpSinif::paketYonu($service, $hpP);
            if (isset($hpYonler[$hpY])) {
                $hpYonler[$hpY]++;
            }
        }
    }
    $hpOzellik = $service->product->upgradableConfigOptions()->count() > 0;
    // bekleyen paket düşürme talebi (dönem sonunda otomatik geçilir)
    $hpTalep = $hpUrun ? $hpSinif::planliTalep($service) : null;
    $hpAktif = $service->status == 'active' && !$hpBekleyenYukseltme && !($hpTalep ?? null);
    // eklentinin kendi "Hostpanel'e giriş" düğmesi İşlemler'de ayrıca gösterildiği için tekrar edilmez
    $hpDigerDugmeler = collect($buttons)->reject(fn ($b) => $hpUrun && str_contains($b['url'] ?? '', '/hostpanel'))->values();
    $hpAlanlar = collect($fields)->reject(fn ($f) => $hpUrun && in_array($f['label'], ['Kullanıcı adı', 'Alan adı'], true))->values();
    $hpKutu = 'bg-background-secondary border border-neutral rounded-xl p-5 flex flex-col';
    $hpDugme = 'flex items-center gap-3 w-full rounded-lg border border-neutral px-4 py-3 text-left font-medium transition';
@endphp
<div class="container mt-8 sm:mt-14">
    @if($invoice = $service->invoices()->where('status', 'pending')->first())
    <div class="w-full mb-4">
        <div class="bg-yellow-500/15 border-l-4 border-yellow-500 text-yellow-800 dark:text-yellow-200 p-4 rounded-lg">
            <p class="font-medium">
                ⚠️ {{ __('services.outstanding_invoice') }}
                <a href="{{ route('invoices.show', $invoice)}}" class="underline underline-offset-2">{{ __('services.view_and_pay') }}</a>.
            </p>
        </div>
    </div>
    @endif

    <div class="flex flex-wrap items-center justify-between gap-2 mb-4">
        <h1 class="text-2xl font-semibold">{{ $service->product->name }}</h1>
        @if($service->cancellation && $service->status == 'active')
        <span class="rounded-full px-3 py-1 text-sm font-semibold bg-orange-500/15 text-orange-600">{{ __('services.statuses.cancellation_pending') }}</span>
        @else
        <span class="rounded-full px-3 py-1 text-sm font-semibold
            @if ($service->status == 'active') bg-green-500/15 text-green-600 @elseif($service->status == 'cancelled') bg-red-500/15 text-red-600 @else bg-orange-500/15 text-orange-600 @endif">
            {{ __('services.statuses.' . $service->status) }}
        </span>
        @endif
    </div>

    <div class="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {{-- Hizmet detayları --}}
        <div class="{{ $hpKutu }}">
            <div class="flex items-center gap-2 mb-3">
                <span class="bg-primary/10 text-primary rounded-lg p-2"><x-ri-file-list-3-line class="size-5" /></span>
                <h2 class="text-lg font-semibold">Hizmet detayları</h2>
            </div>
            <div class="space-y-1.5 text-base">
                @include('services.partials.label')
                <div class="flex justify-between gap-2"><span>Paket:</span><span class="text-base/70 text-right">{{ $service->product->name }}</span></div>
                <div class="flex justify-between gap-2"><span>{{ __('services.price') }}:</span><span class="text-base/70 text-right">{{ $service->formattedPrice }}@if(class_exists(\Paymenter\Extensions\Others\Yonetim\Kur::class) && ($hpYk = \Paymenter\Extensions\Others\Yonetim\Kur::yaklasik((float) $service->price, $service->currency_code)))<br><span class="text-xs text-base/50">{{ $hpYk }}</span>@endif</span></div>
                @if($service->plan->type == 'recurring')
                <div class="flex justify-between gap-2">
                    <span>{{ __('services.billing_cycle') }}:</span>
                    <span class="text-base/70 text-right">{{ __('services.every_period', [
                        'period' => $service->plan->billing_period > 1 ? $service->plan->billing_period : '',
                        'unit' => trans_choice(__('services.billing_cycles.' . $service->plan->billing_unit), $service->plan->billing_period)
                    ]) }}</span>
                </div>
                @if($service->expires_at)
                <div class="flex justify-between gap-2"><span>{{ __('services.renews_on') }}:</span><span class="text-base/70 text-right">{{ $service->expires_at->translatedFormat('j F Y') }}</span></div>
                @endif
                @endif
                @include('services.partials.billing-agreement')
                @foreach ($hpAlanlar as $field)
                <div class="flex justify-between gap-2"><span>{{ $field['label'] }}:</span><span class="text-base/70 text-right">{{ $field['text'] }}</span></div>
                @endforeach
            </div>
        </div>

        {{-- Alan adı --}}
        <div class="{{ $hpKutu }}">
            <div class="flex items-center gap-2 mb-3">
                <span class="bg-primary/10 text-primary rounded-lg p-2"><x-ri-global-line class="size-5" /></span>
                <h2 class="text-lg font-semibold">Alan adı</h2>
            </div>
            @if($hpAlan)
            <a href="http://{{ $hpAlan }}" target="_blank" rel="noopener noreferrer" class="text-xl font-semibold text-primary break-all hover:underline">{{ $hpAlan }}</a>
            @if($hpKullanici)
            <p class="mt-3 text-sm text-base/70">Hostpanel kullanıcı adı: <span class="font-mono">{{ $hpKullanici }}</span></p>
            @endif
            @php
                $hpKul = $hpUrun && $hpKullanici && $service->status == 'active' ? $hpSinif::hesapBilgisi($service) : null;
                $hpPk = $hpKul['package'] ?? null;
            @endphp
            @if($hpKul)
            @php
                $hpRes = collect($hpKul['resources'] ?? []);
                $hpSites = $hpRes->where('type', 'site')->count();
                $hpKutular = $hpRes->where('type', '!=', 'site')->sum('mailboxes_used');
            @endphp
            <div class="mt-3 grid grid-cols-2 gap-2 text-sm">
                <div class="rounded-lg bg-background p-2"><p class="text-base/60">Disk kullanımı</p><p class="font-semibold">{{ $hpSinif::boyut(($hpKul['used_bytes'] ?? 0) / 1048576) }}</p></div>
                <div class="rounded-lg bg-background p-2"><p class="text-base/60">Siteler</p><p class="font-semibold">{{ $hpSites }}{{ !empty($hpPk['max_sites']) ? ' / ' . $hpPk['max_sites'] : '' }}</p></div>
                <div class="rounded-lg bg-background p-2 {{ isset($hpKul['databases_used']) && in_array('web', $hpKul['services'] ?? []) ? '' : 'col-span-2' }}"><p class="text-base/60">Posta kutuları</p><p class="font-semibold">{{ $hpKutular }}{{ !empty($hpPk['max_mailboxes']) ? ' / ' . $hpPk['max_mailboxes'] : '' }}</p></div>
                @if(isset($hpKul['databases_used']) && in_array('web', $hpKul['services'] ?? []))
                <div class="rounded-lg bg-background p-2"><p class="text-base/60">Veritabanları</p><p class="font-semibold">{{ $hpKul['databases_used'] }}{{ !empty($hpPk['max_dbs']) ? ' / ' . $hpPk['max_dbs'] : '' }}</p></div>
                <div class="rounded-lg bg-background p-2"><p class="text-base/60">FTP hesapları</p><p class="font-semibold">{{ $hpKul['ftp_used'] ?? 0 }}{{ !empty($hpPk['max_ftp']) ? ' / ' . $hpPk['max_ftp'] : '' }}</p></div>
                @endif
            </div>
            @endif
            @else
            <p class="text-base/70">Bu hizmete bağlı alan adı yok.</p>
            @endif
        </div>

        {{-- İşlemler --}}
        <div class="{{ $hpKutu }} md:col-span-2 xl:col-span-1">
            <div class="flex items-center gap-2 mb-3">
                <span class="bg-primary/10 text-primary rounded-lg p-2"><x-ri-settings-3-line class="size-5" /></span>
                <h2 class="text-lg font-semibold">{{ __('services.actions') }}</h2>
            </div>
            @if($hpTalep)
            <div class="mb-3 rounded-lg border border-primary/40 bg-primary/10 p-3 text-sm">
                <p class="flex items-center gap-1.5 font-semibold"><x-ri-calendar-schedule-line class="size-4 text-primary" /> Paket düşürme talebi</p>
                <p class="mt-1"><b>{{ $hpTalep['eski_urun'] ?? $service->product->name }}</b> → <b>{{ $hpTalep['yeni_urun'] ?? '' }}</b></p>
                <p class="mt-1 text-base/70">Geçiş <b>{{ \Carbon\Carbon::parse($hpTalep['gecis'])->translatedFormat('d F Y') }}</b> tarihinde otomatik yapılır. O güne kadar mevcut paketinizi kullanırsınız; yenileme faturanız yeni paketin fiyatıyla ({{ number_format((float) $hpTalep['yeni_fiyat'], 2, ',', '.') }} {{ $service->currency_code }}) düzenlenir.</p>
                @if(!empty($hpTalep['siteler']))
                <p class="mt-1 text-red-600 dark:text-red-400">Geçişte silinecek: {{ implode(', ', $hpTalep['siteler']) }}</p>
                @endif
                @if(!empty($hpTalep['hata']))
                <p class="mt-1 rounded-md bg-red-500/10 p-2 text-red-700 dark:text-red-300">Geçiş yapılamadı, her saat yeniden denenir: {{ $hpTalep['hata'] }}</p>
                @endif
                <form method="POST" action="{{ route('hostpanel.talep-iptal', $service) }}" class="mt-2"
                    onsubmit="return confirm('Paket düşürme talebi iptal edilsin mi? Mevcut paketiniz devam eder.')">
                    @csrf
                    <button type="submit" class="rounded-md border border-neutral bg-background px-3 py-1.5 text-sm font-semibold hover:border-red-500 hover:text-red-600">Talebi iptal et</button>
                </form>
            </div>
            @endif
            @if($hpBekleyenYukseltme)
            <p class="mb-3 rounded-lg bg-yellow-500/15 p-3 text-sm text-yellow-800 dark:text-yellow-200">
                Bekleyen bir paket değişikliğiniz var. İlgili fatura ödenince paketiniz güncellenir.
            </p>
            @endif
            <div class="flex flex-col gap-2">
                @if($hpUrun)
                    @if($hpKullanici && $service->status == 'active')
                    <a href="{{ route('hostpanel.sso', $service) }}" target="_blank" rel="noopener noreferrer"
                        class="{{ $hpDugme }} bg-primary text-white border-primary hover:opacity-90">
                        <x-ri-login-box-line class="size-5" /> Hostpanel'e giriş
                    </a>
                    @endif
                    @foreach ([
                        ['yukselt', 'Paket yükseltme', 'ri-arrow-up-circle-line', $hpYonler['yukselt'] > 0, 'Daha büyük bir paket tanımlı değil'],
                        ['dusur', 'Paket düşürme', 'ri-arrow-down-circle-line', $hpYonler['dusur'] > 0, 'Daha küçük bir paket tanımlı değil'],
                        ['ozellik', 'Mevcut paketin özelliklerini değiştir', 'ri-equalizer-line', $hpOzellik, 'Bu pakette değiştirilebilir özellik tanımlı değil'],
                    ] as [$hpMod, $hpEtiket, $hpIkon, $hpVar, $hpNeden])
                        @if($hpAktif && $hpVar)
                        <a href="{{ route('services.upgrade', $service->id) }}?tur={{ $hpMod }}" wire:navigate
                            class="{{ $hpDugme }} hover:border-primary hover:bg-primary/5">
                            <x-dynamic-component :component="$hpIkon" class="size-5 text-primary" /> {{ $hpEtiket }}
                        </a>
                        @else
                        <span class="{{ $hpDugme }} opacity-50 cursor-not-allowed" title="{{ $hpAktif ? $hpNeden : ($hpTalep ? 'Bekleyen paket düşürme talebiniz var' : 'Hizmet aktif değil ya da bekleyen bir değişiklik var') }}">
                            <x-dynamic-component :component="$hpIkon" class="size-5" /> {{ $hpEtiket }}
                        </span>
                        @endif
                    @endforeach
                @elseif($service->upgradable)
                <a href="{{ route('services.upgrade', $service->id) }}" wire:navigate class="{{ $hpDugme }} hover:border-primary hover:bg-primary/5">
                    <x-ri-arrow-up-circle-line class="size-5 text-primary" /> {{ __('services.upgrade') }}
                </a>
                @endif

                @foreach ($hpDigerDugmeler as $button)
                    @if (isset($button['function']))
                    <button type="button" class="{{ $hpDugme }} hover:border-primary hover:bg-primary/5" wire:click="goto('{{ $button['function'] }}')">
                        <x-ri-external-link-line class="size-5 text-primary" /> {{ $button['label'] }}
                    </button>
                    @else
                    <a href="{{ $button['url'] }}" class="{{ $hpDugme }} hover:border-primary hover:bg-primary/5"
                        @if(!empty($button['target'])) target="{{ $button['target'] }}" @endif
                        @if(($button['target'] ?? null) === '_blank') rel="noopener noreferrer" @endif>
                        <x-ri-external-link-line class="size-5 text-primary" /> {{ $button['label'] }}
                    </a>
                    @endif
                @endforeach

                @if($service->cancellable)
                <button type="button" class="{{ $hpDugme }} text-red-600 hover:border-red-500 hover:bg-red-500/5" wire:click="$set('showCancel', true)">
                    <x-ri-close-circle-line class="size-5" />
                    <span wire:loading.remove wire:target="$set('showCancel', true)">{{ __('services.cancel') }}</span>
                    <x-loading target="$set('showCancel', true)" />
                </button>
                @endif
            </div>
            @if($showCancel)
            <x-modal open="true" title="{{ __('services.cancellation', ['service' => $service->product->name]) }}" width="max-w-3xl">
                <livewire:services.cancel :service="$service" />
                <x-slot name="closeTrigger">
                    <div class="flex gap-4">
                        <button wire:click="$set('showCancel', false)" @click="open = false" class="text-primary-100">
                            <x-ri-close-fill class="size-6" />
                        </button>
                    </div>
                </x-slot>
            </x-modal>
            @endif
        </div>
    </div>

    @if (count($views) > 0)
    <div class="bg-background-secondary border border-neutral rounded-xl mt-4 p-4">
        @if (count($views) > 1)
        <div class="flex w-fit mb-2 flex-row flex-wrap">
            @foreach ($views as $view)
            <button wire:click="changeView('{{ $view['name'] }}')"
                class="px-4 py-2 -mb-px focus:outline-none {{ $view['name'] == $currentView ? 'border-b-2 border-gray-400 font-semibold' : 'text-base border-b border-gray-500 ' }}">
                {{ $view['label'] }}
            </button>
            @endforeach
        </div>
        @endif
        <x-loading target="changeView" />
        <div wire:loading.remove wire:target="changeView">
            {!! $extensionView !!}
        </div>
    </div>
    @endif
</div>
