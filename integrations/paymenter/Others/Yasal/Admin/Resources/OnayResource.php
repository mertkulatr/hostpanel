<?php

namespace Paymenter\Extensions\Others\Yasal\Admin\Resources;

use Filament\Actions\Action;
use Filament\Resources\Resource;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Filters\SelectFilter;
use Filament\Tables\Table;
use Illuminate\Database\Eloquent\Model;
use Paymenter\Extensions\Others\Yasal\Admin\Resources\OnayResource\Pages;
use Paymenter\Extensions\Others\Yasal\Models\Metin;
use Paymenter\Extensions\Others\Yasal\Models\Onay;

/** Sözleşme onay kayıtları (salt okunur): kim, hangi siparişte, hangi sürümü, ne zaman, hangi IP'den onayladı. */
class OnayResource extends Resource
{
    protected static ?string $model = Onay::class;

    protected static ?string $slug = 'sozlesme-onaylari';

    protected static ?string $modelLabel = 'onay kaydı';

    protected static ?string $pluralModelLabel = 'Onay kayıtları';

    protected static ?string $navigationLabel = 'Onay kayıtları';

    protected static string|\BackedEnum|null $navigationIcon = 'ri-checkbox-multiple-line';

    protected static string|\UnitEnum|null $navigationGroup = 'Yasal metinler';

    protected static ?int $navigationSort = 2;

    public static function canViewAny(): bool
    {
        return (bool) auth()->user()?->hasPermission('admin.yasal.view');
    }

    public static function canCreate(): bool
    {
        return false;
    }

    public static function canEdit(Model $record): bool
    {
        return false;
    }

    public static function canDelete(Model $record): bool
    {
        return false;
    }

    public static function table(Table $table): Table
    {
        return $table
            ->defaultSort('created_at', 'desc')
            ->modifyQueryUsing(fn ($query) => $query->with(['user', 'metin']))
            ->columns([
                TextColumn::make('created_at')->label('Tarih')->dateTime('d.m.Y H:i:s')->sortable(),
                TextColumn::make('user.email')->label('Müşteri')->searchable()
                    ->description(fn (Onay $r) => trim(($r->user?->first_name ?? '') . ' ' . ($r->user?->last_name ?? '')))
                    ->url(fn (Onay $r) => $r->user ? \App\Admin\Resources\UserResource::getUrl('edit', ['record' => $r->user]) : null),
                TextColumn::make('order_id')->label('Sipariş')->prefix('#')->searchable()
                    ->url(fn (Onay $r) => $r->order_id ? \App\Admin\Resources\OrderResource::getUrl('edit', ['record' => $r->order_id]) : null),
                TextColumn::make('baslik')->label('Metin')->description(fn (Onay $r) => 'Sürüm ' . $r->surum),
                TextColumn::make('tur')->label('Tür')->badge()->formatStateUsing(fn ($state) => $state === 'bilgi' ? 'Bilgilendirme' : 'Onay')
                    ->color(fn ($state) => $state === 'bilgi' ? 'gray' : 'success'),
                TextColumn::make('ip')->label('IP')->searchable(),
                TextColumn::make('user_agent')->label('Tarayıcı')->limit(40)->tooltip(fn (Onay $r) => $r->user_agent)->toggleable(isToggledHiddenByDefault: true),
                TextColumn::make('ozet_hash')->label('Metin özeti (SHA-256)')->limit(16)->tooltip(fn (Onay $r) => $r->ozet_hash)->toggleable(isToggledHiddenByDefault: true),
            ])
            ->filters([
                SelectFilter::make('metin_id')->label('Metin')->options(fn () => Metin::orderBy('sira')->pluck('baslik', 'id')),
            ])
            ->recordActions([
                Action::make('metin')->label('Onaylanan metin')->icon('ri-file-text-line')
                    ->url(fn (Onay $r) => $r->metin ? $r->metin->url() . '?surum=' . $r->surum : null, true),
            ]);
    }

    public static function getPages(): array
    {
        return ['index' => Pages\ListOnaylar::route('/')];
    }
}
