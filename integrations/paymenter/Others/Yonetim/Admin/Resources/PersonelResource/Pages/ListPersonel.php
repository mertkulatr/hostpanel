<?php

namespace Paymenter\Extensions\Others\Yonetim\Admin\Resources\PersonelResource\Pages;

use Filament\Resources\Pages\ListRecords;
use Paymenter\Extensions\Others\Yonetim\Admin\Resources\PersonelResource;

class ListPersonel extends ListRecords
{
    protected static string $resource = PersonelResource::class;

    protected function getHeaderActions(): array
    {
        return PersonelResource::ustEylemler();
    }
}
