<?php

namespace Paymenter\Extensions\Others\Ekip\Admin\Resources;

use Filament\Actions\DeleteAction;
use Filament\Actions\EditAction;
use Filament\Forms\Components\Select;
use Filament\Forms\Components\Textarea;
use Filament\Forms\Components\TextInput;
use Filament\Forms\Components\Toggle;
use Filament\Resources\Resource;
use Filament\Schemas\Components\Section;
use Filament\Schemas\Schema;
use Filament\Tables\Columns\IconColumn;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Table;
use Illuminate\Database\Eloquent\Model;
use Paymenter\Extensions\Others\Ekip\Admin\Resources\DepartmanResource\Pages;
use Paymenter\Extensions\Others\Ekip\Admin\Resources\DepartmanResource\RelationManagers\UyelerRelationManager;
use Paymenter\Extensions\Others\Ekip\Ekip;
use Paymenter\Extensions\Others\Ekip\Models\Departman;

class DepartmanResource extends Resource
{
    protected static ?string $model = Departman::class;

    protected static ?string $slug = 'ekip/departmanlar';

    protected static ?string $modelLabel = 'departman';

    protected static ?string $pluralModelLabel = 'Departmanlar';

    protected static ?string $navigationLabel = 'Departmanlar';

    protected static string|\BackedEnum|null $navigationIcon = 'ri-building-2-line';

    protected static string|\BackedEnum|null $activeNavigationIcon = 'ri-building-2-fill';

    protected static string|\UnitEnum|null $navigationGroup = Ekip::GRUP;

    protected static ?int $navigationSort = 5;

    protected static bool $isGloballySearchable = false;

    public const RENKLER = ['primary' => 'Mavi', 'success' => 'Yeşil', 'warning' => 'Turuncu', 'danger' => 'Kırmızı', 'info' => 'Açık mavi', 'gray' => 'Gri'];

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
        return $schema->columns(1)->components([
            Section::make('Departman')->columns(2)->schema([
                TextInput::make('ad')->label('Departman adı')->required()->maxLength(80)
                    ->unique(ignoreRecord: true)
                    ->helperText('Müşteri destek departmanıysa müşteriler bu adı görür.'),
                Select::make('ust_id')->label('Üst departman')->placeholder('Yok (ana departman)')
                    ->options(function (?Departman $record) {
                        $haric = $record ? self::altAgac($record->id) : [];

                        return Departman::secenekler(fn ($q) => $q->whereNotIn('id', $haric ?: [0]));
                    })
                    ->helperText('Örn. "Web Destek" departmanı "Teknik" altında olabilir. Üst departmana gönderilen duyurular alt departmanlara da gider.'),
                Textarea::make('aciklama')->label('Açıklama')->rows(2)->maxLength(500)->columnSpanFull(),
                Select::make('renk')->label('Renk')->options(self::RENKLER)->default('primary')->required(),
                TextInput::make('sira')->label('Sıra')->numeric()->default(0),
                Toggle::make('musteri_destegi')->label('Müşteri destek departmanı')
                    ->helperText('Açıkken müşteriler destek talebi açarken bu departmanı seçebilir (Paymenter talep departmanları bu listeden otomatik oluşur).'),
                Toggle::make('talep_alir')->label('İç talep alır')->default(true)
                    ->helperText('Diğer departmanlar bu departmana iç talep açabilir.'),
            ]),
        ]);
    }

    /** Departmanın kendisi ve tüm alt departmanları (üst departman seçiminde döngüyü önlemek için). */
    public static function altAgac(int $id): array
    {
        $hepsi = Departman::pluck('ust_id', 'id')->all();
        $sonuc = [$id];
        $degisti = true;
        while ($degisti) {
            $degisti = false;
            foreach ($hepsi as $d => $ust) {
                if ($ust && in_array((int) $ust, $sonuc, true) && !in_array((int) $d, $sonuc, true)) {
                    $sonuc[] = (int) $d;
                    $degisti = true;
                }
            }
        }

        return $sonuc;
    }

    public static function table(Table $table): Table
    {
        return $table
            ->modifyQueryUsing(fn ($query) => $query->withCount('uyeler')->with(['ust', 'uyeler.user', 'uyeler.unvan']))
            ->columns([
                TextColumn::make('ad')->label('Departman')->weight('medium')->searchable()
                    ->formatStateUsing(fn (Departman $r) => $r->tam_ad)
                    ->description(fn (Departman $r) => $r->aciklama),
                TextColumn::make('yoneticiler')->label('Yönetici')
                    ->state(fn (Departman $r) => $r->uyeler->filter(fn ($u) => $u->unvan?->yonetici)->map(fn ($u) => $u->user?->name)->filter()->implode(', '))
                    ->placeholder('—'),
                TextColumn::make('uyeler_count')->label('Üye')->alignCenter()->badge()->color('gray'),
                IconColumn::make('musteri_destegi')->label('Müşteri desteği')->boolean()->alignCenter(),
                IconColumn::make('talep_alir')->label('İç talep')->boolean()->alignCenter(),
            ])
            ->defaultSort('sira')
            ->reorderable('sira')
            ->recordActions([
                EditAction::make()->label('Düzenle'),
                DeleteAction::make()->label('Sil')
                    ->modalDescription('Departman, üyelikleri ve departman sohbeti silinir. Alt departmanlar ana departman olur. Müşteri destek departmanıysa müşteriler artık seçemez.'),
            ])
            ->emptyStateHeading('Henüz departman yok')
            ->emptyStateDescription('Sağ üstten departman ekleyin; ardından üyelerini ve unvanlarını belirleyin.');
    }

    public static function getRelations(): array
    {
        return [UyelerRelationManager::class];
    }

    public static function getPages(): array
    {
        return [
            'index' => Pages\ListDepartmanlar::route('/'),
            'create' => Pages\CreateDepartman::route('/olustur'),
            'edit' => Pages\EditDepartman::route('/{record}/duzenle'),
        ];
    }
}
