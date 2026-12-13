<?php

namespace Paymenter\Extensions\Gateways\HavaleEFT\Admin\Resources;

use App\Enums\InvoiceTransactionStatus;
use App\Helpers\ExtensionHelper;
use Filament\Actions\Action;
use Filament\Forms\Components\Textarea;
use Filament\Notifications\Notification;
use Filament\Resources\Resource;
use Filament\Tables\Columns\TextColumn;
use Filament\Tables\Filters\SelectFilter;
use Filament\Tables\Table;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Support\Facades\DB;
use Paymenter\Extensions\Gateways\HavaleEFT\Admin\Resources\NoticeResource\Pages\ListNotices;
use Paymenter\Extensions\Gateways\HavaleEFT\Models\Notice;

class NoticeResource extends Resource
{
    protected static ?string $model = Notice::class;

    protected static ?string $slug = 'havale-eft-bildirimleri';

    protected static ?string $modelLabel = 'Havale/EFT bildirimi';

    protected static ?string $pluralModelLabel = 'Havale/EFT bildirimleri';

    protected static ?string $navigationLabel = 'Havale/EFT onayları';

    protected static string|\BackedEnum|null $navigationIcon = 'ri-bank-line';

    protected static string|\UnitEnum|null $navigationGroup = 'Administration';

    protected static ?int $navigationSort = 1;

    public static function canViewAny(): bool
    {
        return (bool) auth()->user()?->hasPermission('admin.invoices.viewAny');
    }

    public static function canCreate(): bool
    {
        return false;
    }

    public static function canEdit(Model $record): bool
    {
        return false;
    }

    public static function getNavigationBadge(): ?string
    {
        $n = Notice::where('status', 'pending')->count();

        return $n ? (string) $n : null;
    }

    public static function getNavigationBadgeColor(): ?string
    {
        return 'warning';
    }

    private static function canProcess(): bool
    {
        return (bool) auth()->user()?->hasPermission('admin.invoices.update');
    }

    private static function setTx(Notice $n, InvoiceTransactionStatus $status): void
    {
        ExtensionHelper::addPayment($n->invoice_id, 'HavaleEFT', $n->amount, transactionId: $n->transactionId(), status: $status);
    }

    public static function table(Table $table): Table
    {
        return $table
            ->defaultSort('created_at', 'desc')
            ->columns([
                TextColumn::make('created_at')->label('Bildirim')->dateTime('d.m.Y H:i')->sortable(),
                TextColumn::make('invoice_id')->label('Fatura')
                    ->formatStateUsing(fn ($state, Notice $r) => '#' . ($r->invoice?->number ?: $state))
                    ->url(fn (Notice $r) => $r->invoice ? url('/admin/invoices/' . $r->invoice_id . '/edit') : null),
                TextColumn::make('user.email')->label('Müşteri')->searchable()
                    ->description(fn (Notice $r) => $r->user?->name),
                TextColumn::make('sender')->label('Gönderen')->searchable()->description(fn (Notice $r) => $r->bank),
                TextColumn::make('amount')->label('Tutar')->sortable()
                    ->formatStateUsing(fn ($state, Notice $r) => number_format((float) $state, 2, ',', '.') . ' ' . $r->invoice?->currency_code)
                    ->description(fn (Notice $r) => $r->invoice ? 'Fatura kalan: ' . number_format((float) $r->invoice->remaining, 2, ',', '.') : null),
                TextColumn::make('paid_at')->label('Ödeme tarihi')->date('d.m.Y')->sortable(),
                TextColumn::make('note')->label('Not')->limit(40)->tooltip(fn (Notice $r) => $r->note)->toggleable(isToggledHiddenByDefault: true),
                TextColumn::make('status')->label('Durum')->badge()
                    ->formatStateUsing(fn ($state) => ['pending' => 'Bekliyor', 'approved' => 'Onaylandı', 'rejected' => 'Reddedildi'][$state] ?? $state)
                    ->color(fn ($state) => ['pending' => 'warning', 'approved' => 'success', 'rejected' => 'danger'][$state] ?? 'gray')
                    ->description(fn (Notice $r) => $r->admin_note),
            ])
            ->filters([
                SelectFilter::make('status')->label('Durum')->default('pending')
                    ->options(['pending' => 'Bekliyor', 'approved' => 'Onaylandı', 'rejected' => 'Reddedildi']),
            ])
            ->recordActions([
                Action::make('approve')->label('Onayla')->icon('ri-check-line')->color('success')
                    ->visible(fn (Notice $r) => $r->status === 'pending' && self::canProcess())
                    ->requiresConfirmation()
                    ->modalHeading('Ödemeyi onayla')
                    ->modalDescription(fn (Notice $r) => number_format((float) $r->amount, 2, ',', '.') . ' ' . $r->invoice?->currency_code
                        . ' hesabınıza geçti mi? Onaylayınca tutar faturaya işlenir; fatura tamamen ödenirse hizmet otomatik açılır.')
                    ->action(function (Notice $r) {
                        DB::transaction(function () use ($r) {
                            $r->update(['status' => 'approved', 'processed_by' => auth()->id(), 'processed_at' => now()]);
                            self::setTx($r, InvoiceTransactionStatus::Succeeded);
                        });
                        Notification::make()->title('Ödeme onaylandı')->success()->send();
                    }),
                Action::make('reject')->label('Reddet')->icon('ri-close-line')->color('danger')
                    ->visible(fn (Notice $r) => $r->status === 'pending' && self::canProcess())
                    ->schema([Textarea::make('admin_note')->label('Müşteriye gösterilecek sebep')->maxLength(500)->required()])
                    ->action(function (Notice $r, array $data) {
                        DB::transaction(function () use ($r, $data) {
                            $r->update(['status' => 'rejected', 'admin_note' => $data['admin_note'], 'processed_by' => auth()->id(), 'processed_at' => now()]);
                            self::setTx($r, InvoiceTransactionStatus::Failed);
                        });
                        Notification::make()->title('Bildirim reddedildi')->warning()->send();
                    }),
            ]);
    }

    public static function getPages(): array
    {
        return ['index' => ListNotices::route('/')];
    }
}
