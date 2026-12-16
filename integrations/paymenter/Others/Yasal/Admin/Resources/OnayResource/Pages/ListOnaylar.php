<?php

namespace Paymenter\Extensions\Others\Yasal\Admin\Resources\OnayResource\Pages;

use Filament\Resources\Pages\ListRecords;
use Paymenter\Extensions\Others\Yasal\Admin\Resources\OnayResource;

class ListOnaylar extends ListRecords
{
    protected static string $resource = OnayResource::class;

    protected ?string $subheading = 'Müşterilerin sepette onayladığı sözleşmeler. Kayıtlar silinemez ve değiştirilemez; uyuşmazlıkta delil olarak kullanılır.';
}
