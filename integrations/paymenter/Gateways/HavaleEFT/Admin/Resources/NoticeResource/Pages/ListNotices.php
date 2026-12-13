<?php

namespace Paymenter\Extensions\Gateways\HavaleEFT\Admin\Resources\NoticeResource\Pages;

use Filament\Resources\Pages\ListRecords;
use Paymenter\Extensions\Gateways\HavaleEFT\Admin\Resources\NoticeResource;

class ListNotices extends ListRecords
{
    protected static string $resource = NoticeResource::class;
}
