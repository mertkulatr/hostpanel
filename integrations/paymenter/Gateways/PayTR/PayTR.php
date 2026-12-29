<?php

namespace Paymenter\Extensions\Gateways\PayTR;

use App\Attributes\ExtensionMeta;
use App\Classes\Extension\Gateway;
use App\Helpers\ExtensionHelper;
use App\Models\Invoice;
use Exception;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\View;

/**
 * PayTR iFrame API. Ödeme formu fatura sayfasında açılır; sonuç PayTR'nin "Bildirim URL"sine
 * (https://ALANADI/extensions/gateways/paytr/callback) imzalı olarak gelir ve faturaya işlenir.
 */
#[ExtensionMeta(
    name: 'PayTR',
    description: 'Kredi / banka kartı ve taksitle ödeme (PayTR iFrame).',
    version: '1.0.0',
    author: 'Hostpanel',
    url: 'https://dev.paytr.com',
    icon: 'data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCI+PHJlY3Qgd2lkdGg9IjI0IiBoZWlnaHQ9IjI0IiByeD0iNSIgZmlsbD0iIzAwMmI1YyIvPjx0ZXh0IHg9IjEyIiB5PSIxNiIgZm9udC1zaXplPSI5IiBmb250LWZhbWlseT0iQXJpYWwiIGZvbnQtd2VpZ2h0PSJib2xkIiBmaWxsPSIjZmZmIiB0ZXh0LWFuY2hvcj0ibWlkZGxlIj5QYXlUUjwvdGV4dD48L3N2Zz4=',
)]
class PayTR extends Gateway
{
    public function boot()
    {
        require __DIR__ . '/routes.php';
        View::addNamespace('paytr', __DIR__ . '/resources/views');
    }

    public function getConfig($values = [])
    {
        return [
            ['name' => 'merchant_id', 'label' => 'Mağaza no (merchant_id)', 'type' => 'text', 'required' => true],
            ['name' => 'merchant_key', 'label' => 'Mağaza parola (merchant_key)', 'type' => 'text', 'encrypted' => true, 'required' => true],
            ['name' => 'merchant_salt', 'label' => 'Mağaza gizli anahtar (merchant_salt)', 'type' => 'text', 'encrypted' => true, 'required' => true,
                'description' => 'PayTR mağaza panelinde Bildirim URL olarak şunu girin: ' . url('/extensions/gateways/paytr/callback')],
            ['name' => 'test_mode', 'label' => 'Test modu', 'type' => 'checkbox', 'required' => false],
            ['name' => 'max_installment', 'label' => 'En fazla taksit', 'type' => 'text', 'required' => false, 'default' => '0',
                'description' => '0 = karta göre tüm taksitler, 1 = tek çekim.'],
        ];
    }

    public function canUseGateway($total, $currency, $type, $items = [])
    {
        return in_array(strtoupper($currency), ['TRY', 'USD', 'EUR', 'GBP'], true);
    }

    public static function oid(Invoice $invoice): string
    {
        return 'INV' . $invoice->id . 'T' . time();
    }

    public function tokenHash(string $hashStr): string
    {
        return base64_encode(hash_hmac('sha256', $hashStr . $this->config('merchant_salt'), (string) $this->config('merchant_key'), true));
    }

    public function pay(Invoice $invoice, $total)
    {
        $u = $invoice->user;
        $prop = fn ($k, $d = '') => (string) ($u->properties()->where('key', $k)->value('value') ?: $d);
        $currency = strtoupper($invoice->currency_code) === 'TRY' ? 'TL' : strtoupper($invoice->currency_code);
        $amount = (int) round(((float) $total) * 100);
        $oid = self::oid($invoice);
        $basket = base64_encode(json_encode([['Fatura #' . ($invoice->number ?: $invoice->id), number_format((float) $total, 2, '.', ''), 1]], JSON_UNESCAPED_UNICODE));
        $maxInst = (string) max(0, min(12, (int) $this->config('max_installment')));
        $noInst = $maxInst === '1' ? '1' : '0';
        $test = $this->config('test_mode') ? '1' : '0';
        $ip = request()->ip();
        $hash = $this->tokenHash($this->config('merchant_id') . $ip . $oid . $u->email . $amount . $basket . $noInst . $maxInst . $currency . $test);

        $res = Http::asForm()->timeout(30)->post('https://www.paytr.com/odeme/api/get-token', [
            'merchant_id' => $this->config('merchant_id'),
            'user_ip' => $ip,
            'merchant_oid' => $oid,
            'email' => $u->email,
            'payment_amount' => $amount,
            'paytr_token' => $hash,
            'user_basket' => $basket,
            'debug_on' => $test,
            'no_installment' => $noInst,
            'max_installment' => $maxInst,
            'user_name' => trim($u->name) ?: $u->email,
            'user_address' => trim($prop('address') . ' ' . $prop('city')) ?: 'Belirtilmedi',
            'user_phone' => $prop('phone', '05000000000'),
            'merchant_ok_url' => route('invoices.show', $invoice) . '?checkPayment=true',
            'merchant_fail_url' => route('invoices.show', $invoice),
            'timeout_limit' => 30,
            'currency' => $currency,
            'test_mode' => $test,
            'lang' => 'tr',
        ]);
        $data = $res->json() ?? [];
        if (($data['status'] ?? '') !== 'success') {
            throw new Exception('PayTR: ' . ($data['reason'] ?? ('HTTP ' . $res->status())));
        }

        return view('paytr::pay', ['token' => $data['token']]);
    }

    public function callback(Request $request)
    {
        $oid = (string) $request->input('merchant_oid');
        $status = (string) $request->input('status');
        $totalAmount = (string) $request->input('total_amount');
        $expect = base64_encode(hash_hmac('sha256', $oid . $this->config('merchant_salt') . $status . $totalAmount, (string) $this->config('merchant_key'), true));
        if (!hash_equals($expect, (string) $request->input('hash'))) {
            return response('PAYTR notification failed: bad hash', 400);
        }
        if ($status === 'success' && preg_match('/^INV(\d+)T\d+$/', $oid, $m) && Invoice::find($m[1])) {
            // payment_amount: sepet tutarı (kuruş); total_amount taksit farkını da içerir. İmza yalnızca total_amount'u
            // kapsar: imzasız payment_amount hiçbir zaman tahsil edilen imzalı tutardan fazlasını yazdıramaz
            $paid = min((int) ($request->input('payment_amount') ?: $totalAmount), (int) $totalAmount) / 100;
            ExtensionHelper::addPayment((int) $m[1], 'PayTR', $paid, transactionId: $oid);
        }

        return response('OK', 200)->header('Content-Type', 'text/plain');
    }
}
