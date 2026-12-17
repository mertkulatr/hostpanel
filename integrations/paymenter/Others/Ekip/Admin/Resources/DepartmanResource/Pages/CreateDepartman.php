<?php

namespace Paymenter\Extensions\Others\Ekip\Admin\Resources\DepartmanResource\Pages;

use Filament\Resources\Pages\CreateRecord;
use Paymenter\Extensions\Others\Ekip\Admin\Resources\DepartmanResource;

class CreateDepartman extends CreateRecord
{
    protected static string $resource = DepartmanResource::class;

    protected static bool $canCreateAnother = false;

    protected function getRedirectUrl(): string
    {
        // üyeleri eklemek için düzenleme sayfasına
        return static::getResource()::getUrl('edit', ['record' => $this->record]);
    }
}
