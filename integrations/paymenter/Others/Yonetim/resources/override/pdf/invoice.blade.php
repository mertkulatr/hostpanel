@php
    // Fatura PDF'i: tasarım Yönetim > Fatura tasarımı sayfasından düzenlenir (yonetim::fatura-belge)
    $a = \Paymenter\Extensions\Others\Yonetim\Fatura::ayarlar();
    $proforma = \Paymenter\Extensions\Others\Yonetim\Fatura::proforma($invoice);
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
</style>
</head>
<body>
@include('yonetim::fatura-belge', ['invoice' => $invoice, 'a' => $a, 'ortam' => 'pdf'])

</body>
</html>
