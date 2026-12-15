<div class="flex flex-col gap-4">
    {{ __('services.cancel_are_you_sure') }}

    <x-form.select name="type" label="{{ __('services.cancel_type') }}" required wire:model="type">
        @if ($service->expires_at)
        <option value="end_of_period">{{ __('services.cancel_end_of_period') }}</option>
        @endif
        <option value="immediate">{{ __('services.cancel_immediate') }}</option>
    </x-form.select>

    <x-form.textarea name="reason" label="{{ __('services.cancel_reason') }}" maxlength="255" required wire:model="reason" />

    <template x-if="$wire.type === 'immediate'">
        <div class="bg-orange-700 text-white p-4 rounded">
            {{ __('services.cancel_immediate_warning') }}
        </div>
    </template>

    @php
        $hpBitis = $service->expires_at ? $service->expires_at->translatedFormat('j F Y') : null;
        $hpAd = $service->product->name;
    @endphp
    <div x-data="{
        hpIptal() {
            if (!String($wire.reason || '').trim()) { $wire.cancelService(); return; }
            const hemen = $wire.type === 'immediate' || {{ $hpBitis ? 'false' : 'true' }};
            $store.confirmation.confirm({
                title: 'Hizmet iptalini onaylayın',
                message: hemen ? {{ \Illuminate\Support\Js::from($hpAd . ' hizmeti hemen kapatılacak ve hizmete ait tüm veriler kalıcı olarak silinecek.') }}
                    : {{ \Illuminate\Support\Js::from($hpAd . ' hizmeti ' . ($hpBitis ?? '') . ' tarihinde, ödenmiş dönemin sonunda kapatılacak ve hizmete ait tüm veriler o tarihte kalıcı olarak silinecek.') }},
                legal: window.hpOnayMetin.iptal,
                check: window.hpOnayMetin.kutu,
                tone: 'danger',
                confirmText: hemen ? 'Hizmeti hemen iptal et' : 'Dönem sonunda iptal et',
                cancelText: 'Vazgeç',
                callback: () => $wire.cancelService(),
            });
        }
    }">
    <x-button.danger type="button" wire:loading.attr="disabled" wire:target="cancelService" x-on:click="hpIptal()">
        {{ __('services.cancel') }}
    </x-button.danger>
    </div>
</div>
