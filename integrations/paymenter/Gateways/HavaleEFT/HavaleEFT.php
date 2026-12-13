<?php

namespace Paymenter\Extensions\Gateways\HavaleEFT;

use App\Attributes\ExtensionMeta;
use App\Classes\Extension\Gateway;
use App\Helpers\ExtensionHelper;
use App\Models\Invoice;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Log;
use Illuminate\Support\Facades\Mail;
use Illuminate\Support\Facades\View;
use Paymenter\Extensions\Gateways\HavaleEFT\Models\Notice;

/**
 * Havale / EFT ile ödeme.
 *
 * Müşteri faturada banka hesaplarını ve ödeme açıklamasını görür, ödemeyi yaptıktan sonra "Ödeme bildirimi"
 * gönderir. Bildirim faturaya "işleniyor" durumunda bir ödeme olarak eklenir. Yönetici Havale/EFT Bildirimleri
 * sayfasında hesabı kontrol edip onaylar; onaylanınca fatura ödenir ve hizmet otomatik açılır.
 */
#[ExtensionMeta(
    name: 'Havale / EFT',
    description: 'Banka havalesi / EFT ile ödeme; müşteri ödeme bildirimi gönderir, yönetici onaylar.',
    version: '1.0.0',
    author: 'Hostpanel',
    icon: 'data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCI+PHJlY3Qgd2lkdGg9IjI0IiBoZWlnaHQ9IjI0IiByeD0iNSIgZmlsbD0iIzBmNzY2ZSIvPjxwYXRoIGQ9Ik00IDEwbDgtNSA4IDV6TTYgMTF2NU0xMCAxMXY1TTE0IDExdjVNMTggMTF2NU01IDE3LjVoMTQiIHN0cm9rZT0iI2ZmZiIgc3Ryb2tlLXdpZHRoPSIxLjYiIGZpbGw9Im5vbmUiIHN0cm9rZS1saW5lam9pbj0icm91bmQiLz48L3N2Zz4=',
)]
class HavaleEFT extends Gateway
{
    public function boot()
    {
        require __DIR__ . '/routes.php';
        View::addNamespace('havaleeft', __DIR__ . '/resources/views');
    }

    public function installed()
    {
        ExtensionHelper::runMigrations('extensions/Gateways/HavaleEFT/database/migrations');
    }

    // Ödeme yöntemi yönetim panelinden eklenince tablo oluşturulur.
    public function enabled($gateway = null)
    {
        $this->installed();
    }

    public function getConfig($values = [])
    {
        return [
            [
                'name' => 'accounts',
                'label' => 'Banka hesapları',
                'type' => 'textarea',
                'required' => true,
                'description' => 'Her satıra bir hesap: Banka | Hesap sahibi | IBAN. Örnek: Ziraat Bankası | Firma Ltd. Şti. | TR00 0000 ...',
            ],
            [
                'name' => 'instructions',
                'label' => 'Müşteriye not',
                'type' => 'textarea',
                'required' => false,
                'description' => 'Ödeme ekranında gösterilir (ör. "Açıklamaya fatura numarasını yazmayı unutmayın").',
            ],
            [
                'name' => 'notify_email',
                'label' => 'Bildirim e-postası',
                'type' => 'text',
                'required' => false,
                'description' => 'Yeni ödeme bildirimi gelince bu adrese e-posta gider (SMTP ayarlı olmalı).',
            ],
        ];
    }

    /** "Banka | Sahip | IBAN" satırlarını ayrıştırır. */
    public function accounts(): array
    {
        $out = [];
        foreach (preg_split('/\r?\n/', (string) $this->config('accounts')) as $line) {
            $p = array_map('trim', explode('|', $line));
            if (count($p) >= 3 && $p[2] !== '') {
                $out[] = ['bank' => $p[0], 'holder' => $p[1], 'iban' => $p[2]];
            } elseif (trim($line) !== '') {
                $out[] = ['bank' => '', 'holder' => '', 'iban' => trim($line)];
            }
        }

        return $out;
    }

    public static function reference(Invoice $invoice): string
    {
        return 'FATURA ' . ($invoice->number ?: $invoice->id);
    }

    public function pay(Invoice $invoice, $total)
    {
        return view('havaleeft::pay', [
            'invoice' => $invoice,
            'total' => $total,
            'accounts' => $this->accounts(),
            'instructions' => (string) $this->config('instructions'),
            'reference' => self::reference($invoice),
            'notices' => Notice::where('invoice_id', $invoice->id)->latest()->get(),
        ]);
    }

    public function notify(Request $request, Invoice $invoice)
    {
        abort_unless($invoice->user_id === $request->user()->id, 404);
        if ($invoice->status !== Invoice::STATUS_PENDING) {
            return redirect()->route('invoices.show', $invoice);
        }
        $data = $request->validate([
            'sender' => ['required', 'string', 'max:120'],
            'bank' => ['nullable', 'string', 'max:120'],
            'amount' => ['required', 'numeric', 'min:0.01', 'max:99999999'],
            'paid_at' => ['required', 'date', 'before_or_equal:today'],
            'note' => ['nullable', 'string', 'max:500'],
        ]);
        if (Notice::where('invoice_id', $invoice->id)->where('status', 'pending')->count() >= 3) {
            return redirect()->route('invoices.show', $invoice);
        }
        $notice = Notice::create($data + ['invoice_id' => $invoice->id, 'user_id' => $invoice->user_id]);
        ExtensionHelper::addProcessingPayment($invoice, 'HavaleEFT', $notice->amount, transactionId: $notice->transactionId());

        $to = trim((string) $this->config('notify_email'));
        if ($to !== '') {
            try {
                $u = $invoice->user;
                Mail::raw(
                    "Yeni havale/EFT ödeme bildirimi\n\nFatura: " . self::reference($invoice) . "\nMüşteri: {$u->name} <{$u->email}>\n"
                    . "Gönderen: {$notice->sender}\nBanka: {$notice->bank}\nTutar: {$notice->amount} {$invoice->currency_code}\n"
                    . 'Tarih: ' . $notice->paid_at->format('d.m.Y') . "\nNot: {$notice->note}\n\nOnaylamak için: "
                    . url('/admin/havale-eft-bildirimleri'),
                    fn ($m) => $m->to($to)->subject('Havale/EFT bildirimi: ' . self::reference($invoice))
                );
            } catch (\Throwable $e) {
                Log::warning('Havale bildirimi e-postası gönderilemedi: ' . $e->getMessage());
            }
        }

        return redirect()->route('invoices.show', $invoice);
    }
}
