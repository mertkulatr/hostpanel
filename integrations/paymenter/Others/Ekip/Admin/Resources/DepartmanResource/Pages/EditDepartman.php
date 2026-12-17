<?php

namespace Paymenter\Extensions\Others\Ekip\Admin\Resources\DepartmanResource\Pages;

use Filament\Actions\DeleteAction;
use Filament\Resources\Pages\EditRecord;
use Paymenter\Extensions\Others\Ekip\Admin\Resources\DepartmanResource;

class EditDepartman extends EditRecord
{
    protected static string $resource = DepartmanResource::class;

    public function getTitle(): string
    {
        return $this->record->ad;
    }

    protected function getHeaderActions(): array
    {
        return [DeleteAction::make()->label('Departmanı sil')];
    }
}
