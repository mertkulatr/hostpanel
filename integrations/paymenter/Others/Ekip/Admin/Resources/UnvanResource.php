<?php

namespace Paymenter\Extensions\Others\Ekip\Admin\Resources;

use Filament\Actions\DeleteAction;
use Filament\Actions\EditAction;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\TextInput;
use Filament\Forms\Components\Toggle;
use Filament\Resources\Resource;
use Filament\Schemas\Schema;
use Filament\Tables\Columns\IconColumn;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Table;
use Illuminate\Database\Eloquent\Model;
use Paymenter\Extensions\Others\Ekip\Admin\Resources\UnvanResource\Pages\ManageUnvanlar;
use Paymenter\Extensions\Others\Ekip\Ekip;
use Paymenter\Extensions\Others\Ekip\Models\Unvan;

/** Departman içi unvanlar / alt sınıflar: Departman Yöneticisi, Temsilcisi, Uzman... */
class UnvanResource extends Resource
{
    protected static ?string $model = Unvan::class;

    protected static ?string $slug = 'ekip/unvanlar';

    protected static ?string $modelLabel = 'unvan';

    protected static ?string $pluralModelLabel = 'Unvanlar';

    protected static ?string $navigationLabel = 'Unvanlar';

    protected static string|\BackedEnum|null $navigationIcon = 'ri-medal-line';

    protected static string|\UnitEnum|null $navigationGroup = Ekip::GRUP;

    protected static ?int $navigationSort = 6;

    protected static bool $isGloballySearchable = false;

    public static function canViewAny(): bool
    {
        return Ekip::yetkili('admin.ekip.departmanlar');
    }

    public static function canCreate(): bool
    {
        return self::canViewAny();
    }

    public static function canEdit(Model $record): bool
    {
        return self::canViewAny();
    }

    public static function canDelete(Model $record): bool
    {
        return self::canViewAny();
    }

    public static function form(Schema $schema): Schema
    {
        return $schema->columns(2)->components([
            TextInput::make('ad')->label('Unvan')->required()->maxLength(60)->unique(ignoreRecord: true)->placeholder('ör. Departman Temsilcisi'),
            Select::make('renk')->label('Rozet rengi')->options(DepartmanResource::RENKLER)->default('gray')->required(),
            Toggle::make('yonetici')->label('Yönetici yetkisi')
                ->helperText('Bu unvandaki kişi departmanına duyuru yapabilir, önemli işaretleyebilir ve departman sohbetinin yöneticisi olur.')->columnSpanFull(),
            TextInput::make('sira')->label('Sıra')->numeric()->default(0)->helperText('Listelerde üstte görünecekler küçük sayı alır.'),
        ]);
    }

    public static function table(Table $table): Table
    {
        return $table
            ->modifyQueryUsing(fn ($query) => $query->withCount('uyeler'))
            ->columns([
                TextColumn::make('ad')->label('Unvan')->badge()->color(fn (Unvan $r) => $r->renk)
                    ->icon(fn (Unvan $r) => $r->yonetici ? 'ri-vip-crown-2-line' : null),
                IconColumn::make('yonetici')->label('Yönetici')->boolean()->alignCenter(),
                TextColumn::make('uyeler_count')->label('Kişi')->alignCenter(),
                TextColumn::make('sira')->label('Sıra')->alignCenter(),
            ])
            ->defaultSort('sira')
            ->reorderable('sira')
            ->recordActions([
                EditAction::make()->label('Düzenle'),
                DeleteAction::make()->label('Sil')->modalDescription('Bu unvandaki kişiler departmanlarında unvansız kalır.'),
            ]);
    }

    public static function getPages(): array
    {
        return ['index' => ManageUnvanlar::route('/')];
    }
}
