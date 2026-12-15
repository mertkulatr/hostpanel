<x-filament-panels::page>
    @php($ornek = \Paymenter\Extensions\Others\Yonetim\Admin\Pages\FaturaTasarimi::ornekFatura())
    <div class="grid gap-6 xl:grid-cols-2">
        <div>{{ $this->form }}</div>
        <x-filament::section heading="Önizleme" description="{{ $ornek ? 'Son fatura (#' . $ornek->id . ') kaydedilen ayarlarla. Değişiklikler kaydedince görünür.' : 'Önizleme için en az bir fatura gerekli.' }}">
            @if($ornek)
            <div class="mb-3 flex gap-2">
                <a href="{{ route('yonetim.fatura-onizleme', ['invoice' => $ornek->id, 'pdf' => 1]) }}" target="_blank" class="text-sm text-primary-600 underline">PDF olarak aç</a>
            </div>
            <div class="overflow-auto rounded-lg border border-gray-200 dark:border-white/10" style="background:#fff">
                <iframe wire:key="onizleme-{{ $surum }}" src="{{ route('yonetim.fatura-onizleme', ['invoice' => $ornek->id, 'v' => $surum]) }}"
                    style="width: 100%; min-width: 640px; height: 1000px; border: 0; background: #fff;"></iframe>
            </div>
            @endif
        </x-filament::section>
    </div>
</x-filament-panels::page>
