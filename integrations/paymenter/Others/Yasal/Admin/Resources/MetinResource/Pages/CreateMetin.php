<?php

namespace Paymenter\Extensions\Others\Yasal\Admin\Resources\MetinResource\Pages;

use Filament\Resources\Pages\CreateRecord;
use Paymenter\Extensions\Others\Yasal\Admin\Resources\MetinResource;

class CreateMetin extends CreateRecord
{
    protected static string $resource = MetinResource::class;

    protected function getRedirectUrl(): string
    {
        return $this->getResource()::getUrl('edit', ['record' => $this->record]);
    }
}
