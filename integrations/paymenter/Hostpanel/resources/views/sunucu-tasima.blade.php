<x-filament-panels::page>
    <x-filament::section heading="Müşterileri yeni sunucudaki hesaplarına bağla" description="Önce Hostpanel’in “Sunucu aktarımı” sayfasıyla verileri yeni sunucuya aktarın. Bu sayfa veri taşımaz ve silmez; müşterinin panele giriş düğmesini, askıya alma ve paket işlemlerini yeni sunucuya yönlendirir. Eski panele doğrudan giren müşteriye yeni panelin bağlantısı gösterilir.">
        <div class="grid gap-4 sm:grid-cols-2">
            @foreach(['eski' => 'Eski sunucu (verinin taşındığı)', 'yeni' => 'Yeni sunucu (verinin geldiği)'] as $alan => $etiket)
                <label class="block text-sm">
                    <span class="mb-1 block font-medium">{{ $etiket }}</span>
                    <x-filament::input.wrapper>
                        <x-filament::input.select wire:model.live="{{ $alan }}">
                            <option value="">Seçin</option>
                            @foreach(\Paymenter\Extensions\Servers\Hostpanel\Admin\Pages\SunucuTasima::sunucular() as $s)<option value="{{ $s->id }}">{{ $s->name }}</option>@endforeach
                        </x-filament::input.select>
                    </x-filament::input.wrapper>
                </label>
            @endforeach
        </div>
        <div class="mt-4"><x-filament::button wire:click="denetle" wire:loading.attr="disabled" color="gray">Kontrol et</x-filament::button></div>
        @if($hata)<p class="mt-4 text-sm font-medium text-danger-600">{{ $hata }}</p>@endif
        @foreach($uyarilar as $u)<p class="mt-2 text-sm text-warning-600">{{ $u }}</p>@endforeach
    </x-filament::section>

    @if($satirlar !== null)
        @php($hazir = count(array_filter($satirlar, fn ($x) => $x['durum'] === 'hazir')))
        <x-filament::section :heading="count($satirlar) . ' hizmet eski sunucuda, ' . $hazir . ' tanesi taşınmaya hazır'">
            @if($satirlar)
                <div class="overflow-x-auto">
                    <table class="w-full text-sm">
                        <thead><tr class="text-left text-gray-500"><th style="text-align:left" class="py-2 pe-4">Hizmet</th><th style="text-align:left" class="py-2 pe-4">Müşteri</th><th style="text-align:left" class="py-2 pe-4">Kullanıcı adı</th><th style="text-align:left" class="py-2 pe-4">Durum</th><th style="text-align:left" class="py-2">Ayrıntı</th></tr></thead>
                        <tbody>
                        @foreach($satirlar as $x)
                            <tr class="border-t border-gray-200 dark:border-white/10" wire:key="t{{ $x['id'] }}">
                                <td class="py-2 pe-4 font-medium">#{{ $x['id'] }} {{ $x['ad'] }}</td>
                                <td class="py-2 pe-4">{{ $x['musteri'] }}</td>
                                <td class="py-2 pe-4">{{ $x['eski'] }}{{ $x['yeni'] && $x['yeni'] !== $x['eski'] ? ' → ' . $x['yeni'] : '' }}</td>
                                <td class="py-2 pe-4"><x-filament::badge :color="['hazir' => 'success', 'eksik' => 'warning', 'yok' => 'gray', 'hata' => 'danger'][$x['durum']]">{{ ['hazir' => 'Hazır', 'eksik' => 'Eksik', 'yok' => 'Aktarılmamış', 'hata' => 'Sorun'][$x['durum']] }}</x-filament::badge></td>
                                <td class="py-2">{{ $x['not'] }}</td>
                            </tr>
                        @endforeach
                        </tbody>
                    </table>
                </div>
            @endif
            @if($hazir)
                <label class="mt-4 flex items-center gap-2 text-sm"><x-filament::input.checkbox wire:model="kapat" /> Eski sunucuyu yeni hesaplara kapat ve ürünleri yeni sunucuya bağla</label>
                <div class="mt-4"><x-filament::button wire:click="tasi" wire:loading.attr="disabled" wire:confirm="{{ $hazir }} hizmet yeni sunucuya bağlansın mı? Bu müşteriler bundan sonra yeni sunucudaki verilerini kullanır.">Hazır olanları taşı ({{ $hazir }})</x-filament::button></div>
            @endif
        </x-filament::section>
    @endif
</x-filament-panels::page>
