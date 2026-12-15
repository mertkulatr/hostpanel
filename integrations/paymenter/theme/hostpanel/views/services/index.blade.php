<div class="container mt-14 space-y-4">
    <x-navigation.breadcrumb />
    @forelse ($services as $service)
    <a href="{{ route('services.show', $service) }}" wire:navigate>
        <div class="bg-background-secondary hover:bg-background-secondary/80 border border-neutral p-4 rounded-lg mb-4">
        <div class="flex items-center justify-between mb-2">
            <div class="flex items-center gap-3">
            <div class="bg-secondary/10 p-2 rounded-lg">
                <x-ri-instance-line class="size-5 text-secondary" />
            </div>
            <div class="flex flex-col">
                <span class="font-medium">{{ $service->label }}</span>
                @php $hpAlan = $service->properties->firstWhere('key', 'domain')?->value; @endphp
                @if($hpAlan)
                <span class="text-sm text-primary flex items-center gap-1"><x-ri-global-line class="size-4" /> {{ $hpAlan }}</span>
                @endif
            </div>
            </div>
            <div class="size-5 rounded-md p-0.5
                @if ($service->status == 'active') text-success bg-success/20 
                @elseif($service->status == 'suspended' || $service->status == 'cancelled') text-inactive bg-inactive/20
                @else text-warning bg-warning/20 
                @endif">
                @if ($service->status == 'active')
                    <x-ri-checkbox-circle-fill />
                @elseif($service->status == 'suspended' || $service->status == 'cancelled')
                    <x-ri-forbid-fill />
                @elseif($service->status == 'pending')
                    <x-ri-error-warning-fill />
                @endif
            </div>
        </div>
        <div class="text-base text-sm flex flex-wrap gap-1">
            <span class="font-medium">{{ $service->formattedPrice }}</span>@if(class_exists(\Paymenter\Extensions\Others\Yonetim\Kur::class) && ($hpYk = \Paymenter\Extensions\Others\Yonetim\Kur::yaklasik((float) $service->price, $service->currency_code)))<span class="text-base/50">({{ $hpYk }})</span>@endif ·
            {{
                in_array($service->plan->type, ['recurring']) ?  __('services.every_period', [
                'period' => $service->plan->billing_period > 1 ? $service->plan->billing_period : '',
                'unit' => trans_choice(__('services.billing_cycles.' . $service->plan->billing_unit),
                $service->plan->billing_period)
                ]) : '' }}
                @if($service->expires_at && $service->expires_at > now())
                -  {{ __('services.renews_in') }} 
                <x-tooltip :message="$service->expires_at->translatedFormat('j F Y')">
                    {{ $service->expires_at->longAbsoluteDiffForHumans() }}
                </x-tooltip>
                @endif
            </div>
        </div>
    </a>
    @empty
    <div class="bg-background-secondary border border-neutral p-4 rounded-lg">
        <p class="text-base text-sm">{{ __('services.no_services') }}</p>
    </div>
    @endforelse

    {{ $services->links() }}
</div>
