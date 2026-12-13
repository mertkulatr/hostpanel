@php
    $u = Auth::user();
    $hpPage = class_exists(\Paymenter\Extensions\Others\SiteEditor\Models\Page::class) ? \Paymenter\Extensions\Others\SiteEditor\Models\Page::forKind('dashboard') : null;
    $active = $u->services()->where('status', 'active')->count();
    $unpaid = $u->invoices()->where('status', 'pending')->count();
    $tickets = config('settings.tickets_disabled', false) ? null : $u->tickets()->where('status', '!=', 'closed')->count();
    $tiles = array_filter([
        ['label' => 'Aktif hizmet', 'value' => $active, 'icon' => 'ri-server-line', 'url' => route('services'), 'tone' => 'text-primary bg-primary/10'],
        ['label' => 'Ödenmemiş fatura', 'value' => $unpaid, 'icon' => 'ri-receipt-line', 'url' => route('invoices'), 'tone' => $unpaid ? 'text-warning bg-warning/10' : 'text-success bg-success/10'],
        $tickets !== null ? ['label' => 'Açık destek talebi', 'value' => $tickets, 'icon' => 'ri-customer-service-2-line', 'url' => route('tickets'), 'tone' => 'text-secondary bg-secondary/10'] : null,
    ]);
@endphp
<div class="container mt-10 mb-6">
    <div class="hp-hero-gradient relative overflow-hidden rounded-2xl border border-neutral px-6 py-7 md:px-8">
        <div class="flex flex-col gap-5 md:flex-row md:items-center md:justify-between">
            <div>
                <p class="text-sm font-medium text-base/60">{{ now()->translatedFormat('d F Y, l') }}</p>
                <h1 class="mt-1 text-2xl font-extrabold tracking-tight md:text-3xl">Merhaba {{ $u->first_name ?: $u->name }}</h1>
                <p class="mt-1 text-base/60">{{ __('dashboard.dashboard_description') }}</p>
            </div>
            <div class="flex flex-wrap gap-2">
                <a href="{{ route('home') }}" wire:navigate class="hp-btn-primary"><x-ri-add-line class="size-5" /> Yeni hizmet al</a>
                @if ($tickets !== null)
                <a href="{{ route('tickets.create') }}" wire:navigate class="hp-btn-ghost"><x-ri-customer-service-2-line class="size-5" /> Destek</a>
                @endif
            </div>
        </div>
    </div>

    <div class="mt-6 grid gap-4 {{ count($tiles) == 3 ? 'sm:grid-cols-3' : 'sm:grid-cols-2' }}">
        @foreach ($tiles as $t)
        <a href="{{ $t['url'] }}" wire:navigate class="hp-card flex items-center gap-4 p-5 transition hover:border-primary/40 hover:shadow-md">
            <div class="flex size-12 items-center justify-center rounded-xl {{ $t['tone'] }}">
                <x-dynamic-component :component="$t['icon']" class="size-6" />
            </div>
            <div>
                <div class="text-2xl font-extrabold leading-none">{{ $t['value'] }}</div>
                <div class="mt-1 text-sm text-base/60">{{ $t['label'] }}</div>
            </div>
        </a>
        @endforeach
    </div>

    @if ($hpPage && !empty($hpPage->blocks))
    <div class="mt-8">@include('site.blocks', ['blocks' => $hpPage->blocks, 'compact' => true])</div>
    @endif

    <div class="mt-4 grid items-start gap-8 lg:grid-cols-2">
        <div class="hp-card p-6">
            <div class="mb-5 flex items-center justify-between">
                <h2 class="flex items-center gap-2 text-lg font-bold"><x-ri-archive-stack-line class="size-5 text-primary" /> {{ __('dashboard.active_services') }}</h2>
                <a href="{{ route('services') }}" wire:navigate class="text-sm font-semibold text-primary hover:underline">{{ __('dashboard.view_all') }}</a>
            </div>
            <div class="space-y-3"><livewire:services.widget status="active" /></div>
        </div>

        <div class="grid gap-8">
            <div class="hp-card p-6">
                <div class="mb-5 flex items-center justify-between">
                    <h2 class="flex items-center gap-2 text-lg font-bold"><x-ri-receipt-line class="size-5 text-primary" /> {{ __('dashboard.unpaid_invoices') }}</h2>
                    <a href="{{ route('invoices') }}" wire:navigate class="text-sm font-semibold text-primary hover:underline">{{ __('dashboard.view_all') }}</a>
                </div>
                <div class="space-y-3"><livewire:invoices.widget :limit="3" /></div>
            </div>

            @if ($tickets !== null)
            <div class="hp-card p-6">
                <div class="mb-5 flex items-center justify-between">
                    <h2 class="flex items-center gap-2 text-lg font-bold"><x-ri-customer-service-2-line class="size-5 text-primary" /> {{ __('dashboard.open_tickets') }}</h2>
                    <a href="{{ route('tickets') }}" wire:navigate class="text-sm font-semibold text-primary hover:underline">{{ __('dashboard.view_all') }}</a>
                </div>
                <div class="space-y-3"><livewire:tickets.widget /></div>
            </div>
            @endif
            {!! hook('pages.dashboard') !!}
        </div>
    </div>
</div>
