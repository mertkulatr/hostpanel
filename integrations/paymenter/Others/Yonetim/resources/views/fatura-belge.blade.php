@php
    // Fatura belgesi: PDF (DomPDF) ve müşteri panelinde aynı tasarım. Yalnızca tablo ve basit CSS (DomPDF uyumu).
    use Paymenter\Extensions\Others\Yonetim\Fatura;
    $a = $a ?? Fatura::ayarlar();
    $pdf = ($ortam ?? 'web') === 'pdf';
    $renk = $a['fatura_renk'];
    $vurgu = $a['fatura_vurgu'];
    $proforma = Fatura::proforma($invoice);
    $baslik = $proforma ? $a['fatura_proforma_baslik'] : $a['fatura_baslik'];
    $no = $proforma ? ('P-' . $invoice->id) : $invoice->number;
    $logo = Fatura::logo($a);
    $imza = Fatura::gorsel($a['fatura_imza'] ?: null);
    $saglayan = Fatura::satirlar(trim($a['fatura_saglayan']) !== '' ? $a['fatura_saglayan'] : $invoice->bill_to) ?: [(string) config('settings.company_name', config('app.name'))];
    $alan = array_merge([$invoice->user_name], array_values(array_filter(array_map('strval', (array) $invoice->user_properties))));
    if ($invoice->user?->email && !in_array($invoice->user->email, $alan, true) && !collect($alan)->contains(fn ($s) => str_contains($s, $invoice->user->email))) {
        $alan[] = 'E-posta: ' . $invoice->user->email;
    }
    $odeme = Fatura::satirlar($a['fatura_odeme']);
    $not = $proforma ? $a['fatura_proforma_not'] : $a['fatura_not'];
    $t = $invoice->formattedItemsTotal;
    $vergi = $t->tax > 0;
    $duzeltme = $invoice->adjustmentNotes->filter(fn ($n) => $n->status === \App\Enums\AdjustmentNoteStatus::Active)->sum('amount');
    $damga = match ($invoice->status) { 'paid' => ['ÖDENDİ', '#16a34a'], 'cancelled' => ['İPTAL', '#6b7280'], default => null };
    $durum = match ($invoice->status) { 'paid' => 'Ödendi', 'cancelled' => 'İptal edildi', 'draft' => 'Taslak', default => 'Ödeme bekleniyor' };
    $bicim = fn ($x) => $t->format($x);
@endphp
<div class="fb" style="position: relative; color: #1f2937; font-family: 'DejaVu Sans', 'Segoe UI', Roboto, Arial, sans-serif; font-size: 12px; line-height: 1.45; background: #fff;">
    <style>
        .fb table { border-collapse: collapse; }
        .fb .fb-h { color: {{ $renk }}; font-weight: bold; font-size: 11px; letter-spacing: .3px; text-transform: uppercase; margin: 0 0 3px; }
        .fb .fb-k td { padding: 0; vertical-align: top; }
        .fb .fb-tab { width: 100%; margin-top: 26px; }
        .fb .fb-tab th, .fb .fb-tab td { border: 1.5px solid {{ $vurgu }}; text-align: center; }
        .fb .fb-tab th { color: {{ $renk }}; font-weight: bold; font-size: 13px; padding: 16px 10px; }
        .fb .fb-tab td { padding: 16px 10px; font-size: 13px; }
        .fb .fb-tab td.fb-ac { text-align: left; }
        .fb .fb-top td { padding: 1px 0; font-size: 13px; }
    </style>

    {{-- köşe süsü --}}
    <div style="position: absolute; top: {{ $pdf ? '-36px' : '-40px' }}; right: {{ $pdf ? '-42px' : '-44px' }}; width: 0; height: 0; border-top: 64px solid {{ $vurgu }}; border-left: 64px solid transparent; opacity: .85;"></div>

    <table class="fb-k" style="width: 100%;">
        <tr>
            <td style="width: 55%; padding-top: 70px;">
                <p class="fb-h">Hizmeti sağlayan</p>
                @foreach ($saglayan as $i => $s)
                <div @if($i === 0) style="font-weight: bold;" @endif>{{ $s }}</div>
                @endforeach

                <p class="fb-h" style="margin-top: 16px;">Hizmeti alan</p>
                @foreach ($alan as $i => $s)
                <div @if($i === 0) style="font-weight: bold;" @endif>{{ $s }}</div>
                @endforeach
            </td>
            <td style="width: 45%; text-align: right; padding-right: 30px;">
                @if ($logo)
                <img src="{{ $logo }}" alt="{{ $a['fatura_marka'] }}" style="max-width: 220px; max-height: 90px;">
                @else
                <div style="color: {{ $renk }}; font-size: 30px; font-weight: bold; line-height: 1.05; letter-spacing: 1px;">{{ mb_strtoupper($a['fatura_marka'], 'UTF-8') }}</div>
                @endif
                @if ($a['fatura_slogan'])
                <div style="color: {{ $renk }}; font-size: 14px; margin-top: 4px;">{{ $a['fatura_slogan'] }}</div>
                @endif
                <table style="margin-left: auto; margin-top: 18px; font-size: 12px;">
                    <tr><td style="padding: 1px 10px 1px 0; color: #6b7280; text-align: right;">{{ $proforma ? 'Proforma no' : 'Fatura no' }}</td><td style="text-align: right; font-weight: bold;">{{ $no }}</td></tr>
                    <tr><td style="padding: 1px 10px 1px 0; color: #6b7280; text-align: right;">Tarih</td><td style="text-align: right;">{{ $invoice->created_at->translatedFormat('d.m.Y') }}</td></tr>
                    @if ($invoice->due_at)
                    <tr><td style="padding: 1px 10px 1px 0; color: #6b7280; text-align: right;">Son ödeme</td><td style="text-align: right;">{{ $invoice->due_at->translatedFormat('d.m.Y') }}</td></tr>
                    @endif
                    <tr><td style="padding: 1px 10px 1px 0; color: #6b7280; text-align: right;">Durum</td><td style="text-align: right; font-weight: bold; color: {{ $invoice->status === 'paid' ? '#16a34a' : ($invoice->status === 'cancelled' ? '#6b7280' : '#d97706') }};">{{ $durum }}</td></tr>
                </table>
            </td>
        </tr>
    </table>

    <table class="fb-tab">
        <thead>
            <tr>
                <th style="width: 40%;">Hizmet Açıklaması</th>
                <th style="width: 14%;">Miktar</th>
                <th style="width: 23%;">Birim Fiyat</th>
                <th style="width: 23%;">Toplam Tutar</th>
            </tr>
        </thead>
        <tbody>
            @foreach ($invoice->items as $item)
            <tr>
                <td class="fb-ac">
                    {{ $item->description }}
                    @if ($item->reference && $item->reference->label && $item->reference->label !== $item->description)
                    <br><span style="color: #6b7280; font-size: 11px;">{{ $item->reference->label }}</span>
                    @endif
                </td>
                <td>{{ $item->quantity }}</td>
                <td>{{ $item->formattedPrice }}</td>
                <td>{{ $item->formattedTotal }}</td>
            </tr>
            @endforeach
        </tbody>
    </table>

    <table class="fb-k" style="width: 100%; margin-top: 16px;">
        <tr>
            <td style="width: 50%;">
                <table class="fb-top">
                    @if ($vergi)
                    <tr><td>Ara Toplam: {{ $bicim($t->subtotal) }}</td></tr>
                    <tr><td>{{ $invoice->tax->name ?: 'KDV' }} (%{{ +$invoice->tax->rate }}): {{ $t->formatted->tax }}</td></tr>
                    @endif
                    @if ($duzeltme != 0)
                    <tr><td>Düzeltmeler: {{ $bicim($duzeltme) }}</td></tr>
                    @endif
                    <tr><td style="font-weight: bold; font-size: 14px; color: {{ $renk }}; padding-top: 3px;">Genel Toplam: {{ $invoice->formattedTotal }}</td></tr>
                </table>
            </td>
            <td style="width: 50%; text-align: right;">
                @if ($odeme)
                <p class="fb-h">Ödeme koşulları</p>
                @foreach ($odeme as $s)
                <div>{{ $s }}</div>
                @endforeach
                @endif
            </td>
        </tr>
    </table>

    <table class="fb-k" style="width: 100%; margin-top: 70px;">
        <tr>
            <td style="width: 60%; vertical-align: bottom;">
                <div style="color: {{ $renk }}; font-size: 24px; letter-spacing: 1px;">{{ $baslik }}</div>
                @if ($not)
                <div style="font-style: italic; font-size: 11px; color: #374151; margin-top: 8px; max-width: 330px;">{{ $not }}</div>
                @endif
            </td>
            <td style="width: 40%; text-align: center; vertical-align: bottom;">
                @if ($imza)
                <img src="{{ $imza }}" alt="İmza" style="max-width: 190px; max-height: 110px;">
                @endif
                @if ($a['fatura_imza_ad'])
                <div style="color: {{ $renk }}; font-size: 15px; letter-spacing: 1px; margin-top: 2px;">{{ mb_strtoupper($a['fatura_imza_ad'], 'UTF-8') }}</div>
                @endif
            </td>
        </tr>
    </table>

    @if ($damga && $a['fatura_damga'])
    <div style="position: absolute; left: 34%; top: 300px; border: 3px solid {{ $damga[1] }}; color: {{ $damga[1] }}; font-size: 26px; font-weight: bold; padding: 4px 16px; letter-spacing: 4px; transform: rotate(-12deg); opacity: .35; border-radius: 6px;">{{ $damga[0] }}</div>
    @endif
</div>
