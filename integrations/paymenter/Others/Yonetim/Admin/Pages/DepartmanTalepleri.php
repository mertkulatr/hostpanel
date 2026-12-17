<?php

namespace Paymenter\Extensions\Others\Yonetim\Admin\Pages;

use App\Admin\Resources\TicketResource;
use App\Models\Ticket;
use Filament\Pages\Page;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Concerns\InteractsWithTable;
use Filament\Tables\Contracts\HasTable;
use Filament\Tables\Filters\SelectFilter;
use Filament\Tables\Filters\TernaryFilter;
use Filament\Tables\Table;
use Illuminate\Database\Eloquent\Builder;
use Illuminate\Support\Facades\Auth;

/**
 * Departman talepleri: personel, rolüyle aynı adı taşıyan departmanın taleplerini en üstte görür
 * (ör. "Web Destek" rolü -> "Web Destek" departmanı). İsterse filtreyle tüm talepleri de görebilir.
 */
class DepartmanTalepleri extends Page implements HasTable
{
    use InteractsWithTable;

    protected string $view = 'yonetim::talepler';

    protected static ?string $slug = 'departman-talepleri';

    protected static ?string $title = 'Departman talepleri';

    protected static ?string $navigationLabel = 'Departman talepleri';

    protected static string|\BackedEnum|null $navigationIcon = 'ri-inbox-2-line';

    protected static string|\UnitEnum|null $navigationGroup = 'Administration';

    protected static ?int $navigationSort = 3;

    public static function canAccess(): bool
    {
        return (bool) Auth::user()?->hasPermission('admin.tickets.viewAny');
    }

    /**
     * Kullanıcının departmanları: Ekip eklentisindeki departman üyelikleri (müşteri destek departmanları)
     * ve rolüyle aynı adı taşıyan departman (büyük/küçük harf duyarsız).
     */
    public static function myDepartments(): array
    {
        $ekip = [];
        if (class_exists(\Paymenter\Extensions\Others\Ekip\Ekip::class) && \Paymenter\Extensions\Others\Ekip\Ekip::aktif()) {
            $ekip = \Paymenter\Extensions\Others\Ekip\Models\Departman::whereIn('id', \Paymenter\Extensions\Others\Ekip\Ekip::departmanIdleri((int) Auth::id()))
                ->where('musteri_destegi', true)->pluck('ad')->all();
        }
        $role = mb_strtolower(trim((string) Auth::user()?->role?->name));
        $rol = $role === '' ? [] : array_filter((array) config('settings.ticket_departments', []), fn ($d) => mb_strtolower(trim($d)) === $role);

        return array_values(array_unique(array_merge($ekip, $rol)));
    }

    public static function getNavigationBadge(): ?string
    {
        $deps = static::myDepartments();
        if (!$deps) {
            return null;
        }
        $n = Ticket::whereIn('department', $deps)->where('status', 'open')->count();

        return $n ? (string) $n : null;
    }

    public function getSubheading(): ?string
    {
        $deps = static::myDepartments();

        return $deps
            ? 'Rolünüze ait departman (' . implode(', ', $deps) . ') talepleri en üstte. Diğer departmanlar da aşağıda listelenir.'
            : 'Size bağlı bir departman yok; tüm talepler listeleniyor. Ekip › Departmanlar sayfasından bir departmana üye olursanız (ya da rol adınız departman adıyla aynıysa) o departmanın talepleri öne alınır.';
    }

    public function table(Table $table): Table
    {
        $deps = static::myDepartments();
        $uid = (int) Auth::id();

        return $table
            ->query(function () use ($deps, $uid) {
                $q = Ticket::query()->with(['user', 'assignedTo']);
                if ($deps) {
                    $in = implode(',', array_fill(0, count($deps), '?'));
                    $q->orderByRaw("CASE WHEN department IN ($in) THEN 0 ELSE 1 END", $deps);
                }
                $q->orderByRaw('CASE WHEN assigned_to = ? THEN 0 ELSE 1 END', [$uid])
                    ->orderByRaw("CASE status WHEN 'open' THEN 0 WHEN 'replied' THEN 1 ELSE 2 END")
                    ->orderByDesc('updated_at');

                return $q;
            })
            ->columns([
                TextColumn::make('id')->label('No')->prefix('#'),
                TextColumn::make('subject')->label('Konu')->searchable()->limit(60)->weight('medium'),
                TextColumn::make('department')->label('Departman')->badge()
                    ->color(fn (?string $state) => in_array($state, $deps, true) ? 'primary' : 'gray')
                    ->icon(fn (?string $state) => in_array($state, $deps, true) ? 'ri-star-fill' : null),
                TextColumn::make('status')->label('Durum')->badge()
                    ->formatStateUsing(fn (string $state) => ['open' => 'Açık', 'replied' => 'Yanıtlandı', 'closed' => 'Kapalı'][$state] ?? $state)
                    ->color(fn (string $state) => ['open' => 'success', 'replied' => 'warning', 'closed' => 'gray'][$state] ?? 'gray'),
                TextColumn::make('priority')->label('Öncelik')->badge()
                    ->formatStateUsing(fn (string $state) => ['low' => 'Düşük', 'medium' => 'Orta', 'high' => 'Yüksek'][$state] ?? $state)
                    ->color(fn (string $state) => ['low' => 'gray', 'medium' => 'info', 'high' => 'danger'][$state] ?? 'gray'),
                TextColumn::make('user.name')->label('Müşteri')->searchable(['first_name', 'last_name']),
                TextColumn::make('assignedTo.name')->label('Atanan')->placeholder('Atanmamış'),
                TextColumn::make('updated_at')->label('Son hareket')->since()->sortable(),
            ])
            ->filters([
                TernaryFilter::make('mine')->label('Departmanım')
                    ->placeholder('Tümü (benimkiler üstte)')->trueLabel('Yalnızca departmanım')->falseLabel('Diğer departmanlar')
                    ->queries(
                        true: fn (Builder $q) => $q->whereIn('department', $deps ?: ['-']),
                        false: fn (Builder $q) => $q->where(fn ($w) => $w->whereNotIn('department', $deps ?: ['-'])->orWhereNull('department')),
                        blank: fn (Builder $q) => $q,
                    ),
                SelectFilter::make('status')->label('Durum')->options(['open' => 'Açık', 'replied' => 'Yanıtlandı', 'closed' => 'Kapalı'])
                    ->default('open'),
                SelectFilter::make('department')->label('Departman')
                    ->options(fn () => array_combine((array) config('settings.ticket_departments', []), (array) config('settings.ticket_departments', []))),
            ])
            ->recordUrl(fn (Ticket $record) => TicketResource::getUrl('edit', ['record' => $record]))
            ->emptyStateHeading('Talep yok')
            ->emptyStateDescription('Bu filtrelere uyan destek talebi bulunmuyor.')
            ->paginated([25, 50, 100]);
    }
}
