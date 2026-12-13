<?php

namespace Paymenter\Extensions\Others\SiteEditor\Admin\Resources\PageResource\Pages;

use Filament\Actions\Action;
use Filament\Actions\DeleteAction;
use Filament\Resources\Pages\EditRecord;
use Paymenter\Extensions\Others\SiteEditor\Admin\Resources\PageResource;

class EditPage extends EditRecord
{
    protected static string $resource = PageResource::class;

    protected function getHeaderActions(): array
    {
        return [
            Action::make('view')->label('Sitede görüntüle')->icon('ri-external-link-line')->color('gray')->url(fn () => $this->record->url(), true),
            DeleteAction::make()->visible(fn () => $this->record->kind === 'page'),
        ];
    }
}
