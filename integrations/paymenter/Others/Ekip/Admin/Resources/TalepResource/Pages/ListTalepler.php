<?php

namespace Paymenter\Extensions\Others\Ekip\Admin\Resources\TalepResource\Pages;

use Filament\Actions\CreateAction;
use Filament\Resources\Pages\ListRecords;
use Filament\Schemas\Components\Tabs\Tab;
use Illuminate\Support\Facades\Auth;
use Paymenter\Extensions\Others\Ekip\Admin\Resources\TalepResource;
use Paymenter\Extensions\Others\Ekip\Ekip;

class ListTalepler extends ListRecords
{
    protected static string $resource = TalepResource::class;

    public function getSubheading(): ?string
    {
        return 'Departmanlar arası sorular ve iş istekleri. Çözülen taleplerin çözüm notları "Bilgi bankası" sekmesinde aranabilir.';
    }

    protected function getHeaderActions(): array
    {
        return [CreateAction::make()->label('Yeni iç talep')->icon('ri-add-line')];
    }

    public function getTabs(): array
    {
        $uid = (int) Auth::id();
        $deps = Ekip::departmanIdleri($uid) ?: [0];
        $bana = fn ($q) => $q->where(fn ($w) => $w->whereHas('kisiler', fn ($k) => $k->where('users.id', $uid))
            ->orWhereHas('departmanlar', fn ($d) => $d->whereIn('ext_ekip_departmanlar.id', $deps)));

        return [
            'bana' => Tab::make('Bana / departmanıma gelen')->icon('ri-inbox-2-line')
                ->modifyQueryUsing(fn ($query) => $bana($query)->where('durum', '!=', 'cozuldu')),
            'actiklarim' => Tab::make('Açtıklarım')->icon('ri-send-plane-line')
                ->modifyQueryUsing(fn ($query) => $query->where('olusturan_id', $uid)->where('durum', '!=', 'cozuldu')),
            'acik' => Tab::make('Tüm açıklar')->icon('ri-list-check')
                ->modifyQueryUsing(fn ($query) => $query->where('durum', '!=', 'cozuldu')),
            'bilgi' => Tab::make('Bilgi bankası (çözülenler)')->icon('ri-book-open-line')
                ->modifyQueryUsing(fn ($query) => $query->where('durum', 'cozuldu')),
        ];
    }
}
