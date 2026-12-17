<?php

namespace Paymenter\Extensions\Others\Ekip\Admin\Resources\DepartmanResource\Pages;

use Filament\Actions\Action;
use Filament\Actions\CreateAction;
use Filament\Resources\Pages\ListRecords;
use Paymenter\Extensions\Others\Ekip\Admin\Pages\SirketYapisi;
use Paymenter\Extensions\Others\Ekip\Admin\Resources\DepartmanResource;
use Paymenter\Extensions\Others\Ekip\Admin\Resources\UnvanResource;

class ListDepartmanlar extends ListRecords
{
    protected static string $resource = DepartmanResource::class;

    public function getSubheading(): ?string
    {
        return 'Departmanlar, alt departmanlar ve üyeleri. Bir departmanı açıp "Üyeler" bölümünden kişi ekleyin ve unvanını (Yönetici, Temsilci...) seçin.';
    }

    protected function getHeaderActions(): array
    {
        return [
            Action::make('yapi')->label('Şirket yapısını gör')->icon('ri-organization-chart')->color('gray')->url(SirketYapisi::getUrl()),
            Action::make('unvan')->label('Unvanlar')->icon('ri-medal-line')->color('gray')->url(UnvanResource::getUrl()),
            CreateAction::make()->label('Yeni departman')->icon('ri-add-line'),
        ];
    }
}
