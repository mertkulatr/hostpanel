<?php

namespace Paymenter\Extensions\Gateways\Iyzico;

use App\Attributes\ExtensionMeta;
use App\Classes\Extension\Gateway;
use App\Helpers\ExtensionHelper;
use App\Models\Invoice;
use App\Models\InvoiceTransaction;
use Exception;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Str;

/**
 * iyzico Ödeme Formu (Checkout Form). Müşteri iyzico'nun güvenli sayfasına yönlenir, kart / taksit / iyzico
 * cüzdanıyla öder, dönüşte ödeme iyzico API'sinden doğrulanıp faturaya işlenir.
 */
#[ExtensionMeta(
    name: 'iyzico',
    description: 'Kredi / banka kartı ve taksitle ödeme (iyzico Ödeme Formu).',
    version: '1.0.0',
    author: 'Hostpanel',
    url: 'https://dev.iyzipay.com',
    icon: 'data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCI+PHJlY3Qgd2lkdGg9IjI0IiBoZWlnaHQ9IjI0IiByeD0iNSIgZmlsbD0iIzFlNjRmZiIvPjxyZWN0IHg9IjQiIHk9IjciIHdpZHRoPSIxNiIgaGVpZ2h0PSIxMSIgcng9IjIiIHN0cm9rZT0iI2ZmZiIgc3Ryb2tlLXdpZHRoPSIxLjYiIGZpbGw9Im5vbmUiLz48cGF0aCBkPSJNNCAxMWgxNiIgc3Ryb2tlPSIjZmZmIiBzdHJva2Utd2lkdGg9IjEuNiIvPjwvc3ZnPg==',
)]
class Iyzico extends Gateway
{
    public function boot()
    {
        require __DIR__ . '/routes.php';
    }

    public function getConfig($values = [])
    {
        return [
            ['name' => 'api_key', 'label' => 'API anahtarı', 'type' => 'text', 'required' => true],
            ['name' => 'secret_key', 'label' => 'Gizli anahtar', 'type' => 'text', 'encrypted' => true, 'required' => true],
            ['name' => 'sandbox', 'label' => 'Test (sandbox) modu', 'type' => 'checkbox', 'required' => false,
                'description' => 'sandbox-merchant.iyzipay.com anahtarlarıyla deneme yapmak için açın.'],
            ['name' => 'installments', 'label' => 'İzin verilen taksitler', 'type' => 'text', 'required' => false,
                'default' => '1,2,3,6,9', 'description' => 'Virgülle ayırın (ör. 1,2,3,6,9). Boş bırakılırsa tek çekim.'],
        ];
    }

    public function canUseGateway($total, $currency, $type, $items = [])
    {
        return in_array(strtoupper($currency), ['TRY', 'USD', 'EUR', 'GBP'], true);
    }

    private function base(): string
    {
        return $this->config('sandbox') ? 'https://sandbox-api.iyzipay.com' : 'https://api.iyzipay.com';
    }

    /** IYZWSv2 imzalı istek. */
    public function request(string $path, array $body): array
    {
        $json = json_encode($body, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
        $rnd = (string) round(microtime(true) * 1000) . Str::random(8);
        $sig = hash_hmac('sha256', $rnd . $path . $json, (string) $this->config('secret_key'));
        $auth = base64_encode('apiKey:' . $this->config('api_key') . '&randomKey:' . $rnd . '&signature:' . $sig);
        $res = Http::withHeaders(['Authorization' => 'IYZWSv2 ' . $auth, 'x-iyzi-rnd' => $rnd, 'Content-Type' => 'application/json', 'Accept' => 'application/json'])
            ->timeout(30)->withBody($json, 'application/json')->post($this->base() . $path);
        $data = $res->json() ?? [];
        if (($data['status'] ?? '') !== 'success') {
            throw new Exception('iyzico: ' . ($data['errorMessage'] ?? ('HTTP ' . $res->status())));
        }

        return $data;
    }

    private static function money($v): string
    {
        $s = rtrim(rtrim(number_format((float) $v, 2, '.', ''), '0'), '.');

        return str_contains($s, '.') ? $s : $s . '.0';
    }

    public function pay(Invoice $invoice, $total)
    {
        $u = $invoice->user;
        $parts = preg_split('/\s+/', trim((string) $u->name), 2);
        $first = $u->first_name ?: ($parts[0] ?? 'Müşteri');
        $last = $u->last_name ?: ($parts[1] ?? '-');
        $prop = fn ($k, $d = '') => (string) ($u->properties()->where('key', $k)->value('value') ?: $d);
        $city = $prop('city', 'Istanbul');
        $country = $prop('country', 'Turkey');
        $address = trim($prop('address') . ' ' . $prop('address2')) ?: 'Adres belirtilmedi';
        $price = self::money($total);
        $inst = array_values(array_filter(array_map('intval', explode(',', (string) ($this->config('installments') ?: '1'))), fn ($i) => in_array($i, [1, 2, 3, 6, 9, 12], true)));

        $data = $this->request('/payment/iyzipos/checkoutform/initialize/auth/ecom', [
            'locale' => 'tr',
            'conversationId' => (string) $invoice->id,
            'price' => $price,
            'paidPrice' => $price,
            'currency' => strtoupper($invoice->currency_code) === 'TRY' ? 'TRY' : strtoupper($invoice->currency_code),
            'basketId' => 'INV' . $invoice->id,
            'paymentGroup' => 'PRODUCT',
            'callbackUrl' => route('extensions.gateways.iyzico.callback', $invoice),
            'enabledInstallments' => $inst ?: [1],
            'buyer' => [
                'id' => (string) $u->id,
                'name' => $first,
                'surname' => $last,
                'email' => $u->email,
                'gsmNumber' => $prop('phone') ?: null,
                'identityNumber' => preg_replace('/\D/', '', $prop('tax_id') ?: $prop('identity_number')) ?: '11111111111',
                'registrationAddress' => $address,
                'city' => $city,
                'country' => $country,
                'zipCode' => $prop('zip') ?: null,
                'ip' => request()->ip(),
            ],
            'billingAddress' => ['contactName' => trim("$first $last"), 'city' => $city, 'country' => $country, 'address' => $address],
            'basketItems' => [[
                'id' => 'INV' . $invoice->id,
                'name' => 'Fatura #' . ($invoice->number ?: $invoice->id),
                'category1' => 'Hosting',
                'itemType' => 'VIRTUAL',
                'price' => $price,
            ]],
        ]);

        return $data['paymentPageUrl'];
    }

    public function callback(Request $request, Invoice $invoice)
    {
        $token = (string) $request->input('token');
        if ($token !== '') {
            try {
                $d = $this->request('/payment/iyzipos/checkoutform/auth/ecom/detail', [
                    'locale' => 'tr', 'conversationId' => (string) $invoice->id, 'token' => $token,
                ]);
                if (($d['paymentStatus'] ?? '') === 'SUCCESS' && ($d['basketId'] ?? '') === 'INV' . $invoice->id) {
                    ExtensionHelper::addPayment($invoice->id, 'Iyzico', $d['paidPrice'] ?? $d['price'],
                        fee: isset($d['iyziCommissionFee']) ? (float) $d['iyziCommissionFee'] + (float) ($d['iyziCommissionRateAmount'] ?? 0) : null,
                        transactionId: (string) $d['paymentId']);
                }
            } catch (Exception $e) {
                report($e);
            }
        }

        return redirect()->route('invoices.show', $invoice);
    }

    public function supportsRefunds(): bool
    {
        return false;
    }
}
