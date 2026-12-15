@php
    // Fatura PDF'i: tasarım Yönetim > Fatura tasarımı sayfasından düzenlenir (yonetim::fatura-belge)
    $a = \Paymenter\Extensions\Others\Yonetim\Fatura::ayarlar();
    $proforma = \Paymenter\Extensions\Others\Yonetim\Fatura::proforma($invoice);
    $tx = $invoice->transactions->where('status', \App\Enums\InvoiceTransactionStatus::Succeeded);
@endphp
<!doctype html>
<html lang="tr">
<head>
<meta charset="UTF-8">
<title>{{ $proforma ? $a['fatura_proforma_baslik'] . ' P-' . $invoice->id : $a['fatura_baslik'] . ' ' . $invoice->number }}</title>
<style>
    @page { margin: 36px 42px; }
    * { font-family: 'DejaVu Sans', sans-serif; }
    body { margin: 0; }
    .od { width: 100%; margin-top: 26px; border-collapse: collapse; font-size: 10px; }
    .od th { color: {{ $a['fatura_renk'] }}; text-align: left; border-bottom: 1.5px solid {{ $a['fatura_vurgu'] }}; padding: 6px 4px; }
    .od td { padding: 6px 4px; border-bottom: 1px solid #eee; }
</style>
</head>
<body>
@include('yonetim::fatura-belge', ['invoice' => $invoice, 'a' => $a, 'ortam' => 'pdf'])

@if ($tx->isNotEmpty())
<table class="od">
    <thead><tr><th>Ödeme / dekont no</th><th>Tarih</th><th>Ödeme yöntemi</th><th style="text-align:right">Tutar</th></tr></thead>
    <tbody>
    @foreach ($tx as $tr)
        <tr><td>{{ $tr->transaction_id ?: '-' }}</td><td>{{ $tr->created_at->translatedFormat('d.m.Y H:i') }}</td>
            <td>{{ $tr->gateway ? $tr->gateway->name : 'Bakiye' }}</td>
            <td style="text-align:right">{{ $tr->formattedAmount }}@if ($tr->refunded_amount > 0)<br>İade: {{ $tr->formattedRefundedAmount }}@endif</td></tr>
    @endforeach
    </tbody>
</table>
@endif
</body>
</html>
