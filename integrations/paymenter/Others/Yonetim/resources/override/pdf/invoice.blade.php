@php
    // Türkçe fatura: logo üstünde ÖDENDİ / ÖDENMEDİ damgası, KDV dökümü, proforma ayrımı
    $proforma = !$invoice->number && config('settings.invoice_proforma', false);
    $title = $proforma ? 'PROFORMA FATURA' : 'FATURA';
    $no = $proforma ? ('P-' . $invoice->id) : $invoice->number;
    $st = $invoice->status;
    $stamp = match ($st) { 'paid' => ['ÖDENDİ', '#16a34a'], 'cancelled' => ['İPTAL', '#6b7280'], 'draft' => ['TASLAK', '#6b7280'], default => ['ÖDENMEDİ', '#dc2626'] };
    $stLabel = match ($st) { 'paid' => 'Ödendi', 'cancelled' => 'İptal edildi', 'draft' => 'Taslak', default => 'Ödeme bekleniyor' };
    $t = $invoice->formattedItemsTotal;
    $hasTax = $t->tax > 0;
    $adjustmentsTotal = $invoice->adjustmentNotes->filter(fn ($n) => $n->status === \App\Enums\AdjustmentNoteStatus::Active)->sum('amount');
    $adjustmentsPrice = new \App\Classes\Price(['price' => $adjustmentsTotal, 'currency' => $invoice->currency]);
    $logo = config('settings.logo') ? public_path('storage/' . config('settings.logo')) : null;
    $company = config('settings.company_name', config('app.name'));
    $tx = $invoice->transactions->where('status', \App\Enums\InvoiceTransactionStatus::Succeeded);
@endphp
<!doctype html>
<html lang="tr">
<head>
<meta charset="UTF-8">
<title>{{ $title }} {{ $no }}</title>
<style>
    @page { margin: 36px 42px; }
    * { font-family: 'DejaVu Sans', sans-serif; }
    body { font-size: 11px; color: #1f2937; }
    .muted { color: #6b7280; }
    .head { width: 100%; border-collapse: collapse; }
    .head td { vertical-align: top; }
    .brand { position: relative; height: 70px; }
    .brand img { max-height: 54px; max-width: 220px; }
    .brand .name { font-size: 22px; font-weight: bold; color: #111827; }
    .stamp { position: absolute; left: 70px; top: 6px; border: 3px solid {{ $stamp[1] }}; color: {{ $stamp[1] }};
             font-size: 22px; font-weight: bold; padding: 4px 14px; letter-spacing: 3px; transform: rotate(-12deg);
             opacity: .82; border-radius: 6px; }
    .doc { text-align: right; }
    .doc h1 { margin: 0; font-size: 22px; letter-spacing: 2px; color: #111827; }
    .doc table { margin-left: auto; margin-top: 8px; border-collapse: collapse; }
    .doc td { padding: 2px 0 2px 14px; text-align: right; }
    .badge { display: inline-block; padding: 2px 8px; border-radius: 10px; color: #fff; background: {{ $stamp[1] }}; font-size: 10px; }
    .parties { width: 100%; margin-top: 26px; border-collapse: collapse; }
    .parties td { width: 50%; vertical-align: top; padding: 12px 14px; background: #f9fafb; border: 1px solid #e5e7eb; }
    .parties h4 { margin: 0 0 6px; font-size: 9px; letter-spacing: 1.5px; color: #6b7280; }
    .items { width: 100%; margin-top: 26px; border-collapse: collapse; }
    .items th { background: #111827; color: #fff; font-size: 9px; letter-spacing: 1px; padding: 8px; text-align: left; }
    .items td { padding: 9px 8px; border-bottom: 1px solid #e5e7eb; }
    .r { text-align: right !important; }
    .totals { width: 300px; margin-left: auto; margin-top: 16px; border-collapse: collapse; }
    .totals td { padding: 6px 8px; }
    .totals .grand td { border-top: 2px solid #111827; font-size: 14px; font-weight: bold; }
    .sec { margin-top: 30px; font-size: 12px; font-weight: bold; }
    .note { margin-top: 28px; padding: 10px 12px; border-left: 3px solid #6366f1; background: #f5f3ff; font-size: 10px; }
    .foot { position: fixed; bottom: -10px; left: 0; right: 0; text-align: center; font-size: 9px; color: #9ca3af; }
</style>
</head>
<body>
<table class="head"><tr>
    <td style="width:55%">
        <div class="brand">
            @if ($logo && is_file($logo))<img src="{{ $logo }}" alt="{{ $company }}">@else<div class="name">{{ $company }}</div>@endif
            <div class="stamp">{{ $stamp[0] }}</div>
        </div>
    </td>
    <td class="doc">
        <h1>{{ $title }}</h1>
        <table>
            <tr><td class="muted">{{ $proforma ? 'Proforma no' : 'Fatura no' }}</td><td><b>{{ $no }}</b></td></tr>
            <tr><td class="muted">Düzenlenme tarihi</td><td>{{ $invoice->created_at->translatedFormat('d F Y') }}</td></tr>
            @if ($invoice->due_at)<tr><td class="muted">Son ödeme tarihi</td><td>{{ $invoice->due_at->translatedFormat('d F Y') }}</td></tr>@endif
            <tr><td class="muted">Durum</td><td><span class="badge">{{ $stLabel }}</span></td></tr>
        </table>
    </td>
</tr></table>

<table class="parties"><tr>
    <td><h4>DÜZENLEYEN</h4><b>{{ $company }}</b><br>{!! nl2br(e($invoice->bill_to && $invoice->bill_to !== $company ? $invoice->bill_to : '')) !!}</td>
    <td><h4>SAYIN</h4><b>{{ $invoice->user_name }}</b><br>
        @foreach ($invoice->user_properties as $property){{ $property }}<br>@endforeach
    </td>
</tr></table>

<table class="items">
    <thead><tr><th>AÇIKLAMA</th><th class="r" style="width:50px">ADET</th><th class="r" style="width:110px">BİRİM FİYAT</th><th class="r" style="width:110px">TUTAR</th></tr></thead>
    <tbody>
    @foreach ($invoice->items as $item)
        <tr><td>{{ $item->description }}@if ($item->reference && $item->reference->label)<br><span class="muted">{{ $item->reference->label }}</span>@endif</td>
            <td class="r">{{ $item->quantity }}</td><td class="r">{{ $item->formattedPrice }}</td><td class="r">{{ $item->formattedTotal }}</td></tr>
    @endforeach
    </tbody>
</table>

<table class="totals">
    @if ($hasTax)
    <tr><td class="muted">Ara toplam (KDV hariç)</td><td class="r">{{ $t->format($t->price - $t->tax) }}</td></tr>
    <tr><td class="muted">{{ $invoice->tax->name ?? 'KDV' }} (%{{ rtrim(rtrim(number_format((float) ($invoice->tax->rate ?? 0), 2, ',', ''), '0'), ',') }})</td><td class="r">{{ $t->formatted->tax }}</td></tr>
    @endif
    @if ($adjustmentsTotal != 0)
    <tr><td class="muted">Düzeltmeler</td><td class="r">{{ $adjustmentsPrice->format($adjustmentsTotal) }}</td></tr>
    @endif
    <tr class="grand"><td>Genel toplam{{ $hasTax ? ' (KDV dahil)' : '' }}</td><td class="r">{{ $invoice->formattedTotal }}</td></tr>
</table>

@if ($tx->isNotEmpty())
<div class="sec">Ödemeler</div>
<table class="items">
    <thead><tr><th>İŞLEM / DEKONT NO</th><th>TARİH</th><th>ÖDEME YÖNTEMİ</th><th class="r">TUTAR</th></tr></thead>
    <tbody>
    @foreach ($tx as $tr)
        <tr><td>{{ $tr->transaction_id ?: '-' }}</td><td>{{ $tr->created_at->translatedFormat('d M Y H:i') }}</td>
            <td>{{ $tr->gateway ? $tr->gateway->name : 'Bakiye' }}</td><td class="r">{{ $tr->formattedAmount }}@if ($tr->refunded_amount > 0)<br><span class="muted">İade: {{ $tr->formattedRefundedAmount }}</span>@endif</td></tr>
    @endforeach
    </tbody>
</table>
@endif

@if ($proforma)
<div class="note">Bu belge bir <b>proforma faturadır</b>; ödeme yapıldığında resmî fatura numarası verilir. Ödeme sonrası hizmet süreniz otomatik uzatılır.</div>
@endif

<div class="foot">{{ $company }} · {{ url('/') }} · Bu belge elektronik ortamda oluşturulmuştur.</div>
</body>
</html>
