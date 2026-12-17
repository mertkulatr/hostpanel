<?php

namespace Paymenter\Extensions\Others\Ekip\Admin\Resources\UnvanResource\Pages;

use Filament\Actions\CreateAction;
use Filament\Resources\Pages\ManageRecords;
use Paymenter\Extensions\Others\Ekip\Admin\Resources\UnvanResource;

class ManageUnvanlar extends ManageRecords
{
    protected static string $resource = UnvanResource::class;

    public function getSubheading(): ?string
    {
        return 'Departman içi görevler (alt sınıflar). Kişilere unvan, departman sayfasındaki "Üyeler" bölümünden verilir.';
    }

    protected function getHeaderActions(): array
    {
        return [CreateAction::make()->label('Yeni unvan')->icon('ri-add-line')];
    }
}
