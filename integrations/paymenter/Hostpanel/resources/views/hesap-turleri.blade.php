<x-filament-panels::page>
    {{ $this->form }}

    @php($paketler = \Paymenter\Extensions\Servers\Hostpanel\Admin\Pages\HesapTurleri::paketler())
    <x-filament::section heading="Paket geçişleri" description="Müşteri, hizmet sayfasındaki “Paketi değiştir” düğmesiyle aşağıdaki paketlere geçebilir. Yöneticiler Hizmetler > Düzenle sayfasındaki “Paketi değiştir” düğmesiyle istediği Hostpanel paketine geçirebilir. Geçişte veriler korunur; kullanım yeni pakete sığmıyorsa geçiş yapılmaz.">
        @if($paketler->isEmpty())
            <p class="text-sm text-gray-500">Hostpanel sunucusuna bağlı ürün yok.</p>
        @else
            <div class="overflow-x-auto">
                <table class="w-full text-sm">
                    <thead><tr class="text-left text-gray-500"><th class="py-2 pe-4">Paket</th><th class="py-2 pe-4">Hesap türü</th><th class="py-2">Geçebileceği paketler</th></tr></thead>
                    <tbody>
                    @foreach($paketler as $p)
                        @php($rol = \App\Helpers\ExtensionHelper::settingsToArray($p->settings)['role'] ?? 'customer')
                        <tr class="border-t border-gray-200 dark:border-white/10">
                            <td class="py-2 pe-4 font-medium">{{ $p->name }}</td>
                            <td class="py-2 pe-4">{{ \Paymenter\Extensions\Servers\Hostpanel\Hostpanel::tur($rol)['label'] }}</td>
                            <td class="py-2">{{ $p->upgrades->pluck('name')->join(', ') ?: '— (geçiş kapalı)' }}</td>
                        </tr>
                    @endforeach
                    </tbody>
                </table>
            </div>
        @endif
    </x-filament::section>

    <x-filament::section heading="Sunucu dağılımı" description="Yeni hesaplar, açık sunucular arasında satılan disk toplamı en az olana açılır. Yeni sunucu eklemek ya da birini yeni hesaba kapatmak için: Sunucular.">
        <div class="overflow-x-auto">
            <table class="w-full text-sm">
                <thead><tr class="text-left text-gray-500"><th class="py-2 pe-4">Sunucu</th><th class="py-2 pe-4">Hizmet</th><th class="py-2 pe-4">Satılan disk</th><th class="py-2">Yeni hesap</th></tr></thead>
                <tbody>
                @foreach(\Paymenter\Extensions\Servers\Hostpanel\Hostpanel::dagilim() as $d)
                    <tr class="border-t border-gray-200 dark:border-white/10">
                        <td class="py-2 pe-4 font-medium">{{ $d['sunucu']->name }}</td>
                        <td class="py-2 pe-4">{{ $d['hizmet'] }}</td>
                        <td class="py-2 pe-4">{{ \Paymenter\Extensions\Servers\Hostpanel\Hostpanel::boyut($d['mb']) }}</td>
                        <td class="py-2">{{ $d['acik'] ? 'Açık' : 'Kapalı' }}</td>
                    </tr>
                @endforeach
                </tbody>
            </table>
        </div>
    </x-filament::section>
</x-filament-panels::page>
