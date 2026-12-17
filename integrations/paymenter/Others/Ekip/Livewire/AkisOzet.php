<?php

namespace Paymenter\Extensions\Others\Ekip\Livewire;

use Illuminate\Support\Facades\Auth;
use Livewire\Component;
use Paymenter\Extensions\Others\Ekip\Admin\Pages\Mesajlar;
use Paymenter\Extensions\Others\Ekip\Admin\Resources\TalepResource;
use Paymenter\Extensions\Others\Ekip\Ekip;
use Paymenter\Extensions\Others\Ekip\Models\Gonderi;

/** Yönetim ana sayfasında: son duyurular, okunmamış mesaj ve bekleyen iç talep sayısı. */
class AkisOzet extends Component
{
    public function render()
    {
        $uid = (int) Auth::id();
        if (!Ekip::personelMi($uid)) {
            return '<div></div>';
        }

        return view('ekip::akis-ozet', [
            'gonderiler' => Gonderi::gorunur($uid)->with(['user', 'departmanlar'])->orderByDesc('sabit')->orderByDesc('onemli')->orderByDesc('id')
                ->where('created_at', '>', now()->subDays(30))->limit(3)->get(),
            'mesaj' => array_sum(Mesajlar::okunmamis($uid)),
            'talep' => (int) TalepResource::getNavigationBadge(),
        ]);
    }
}
