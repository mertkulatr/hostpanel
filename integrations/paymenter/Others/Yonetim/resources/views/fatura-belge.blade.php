@php
    // Fatura belgesi: PDF (DomPDF) ve müşteri panelinde aynı tasarım. Yalnızca tablo ve basit CSS (DomPDF uyumu).
    use Paymenter\Extensions\Others\Yonetim\Fatura;
    use App\Enums\InvoiceTransactionStatus as TS;
    $a = $a ?? Fatura::ayarlar();
    $pdf = ($ortam ?? 'web') === 'pdf';
    $renk = $a['fatura_renk'];
    $vurgu = $a['fatura_vurgu'];
    $proforma = Fatura::proforma($invoice);
    $baslik = mb_convert_case($proforma ? $a['fatura_proforma_baslik'] : $a['fatura_baslik'], MB_CASE_TITLE, 'UTF-8');
    $no = $proforma ? ('P-' . $invoice->id) : $invoice->number;
    $logo = Fatura::logo($a);
    $imza = Fatura::gorsel($a['fatura_imza'] ?: null);
    $saglayan = Fatura::satirlar(trim($a['fatura_saglayan']) !== '' ? $a['fatura_saglayan'] : $invoice->bill_to) ?: [(string) config('settings.company_name', config('app.name'))];
    $alan = Fatura::alici($invoice);
    $odeme = $invoice->status === 'paid' ? [] : Fatura::satirlar($a['fatura_odeme']);
    $not = $proforma ? $a['fatura_proforma_not'] : $a['fatura_not'];
    $t = $invoice->formattedItemsTotal;
    $vergi = $t->tax > 0;
    $bicim = fn ($x) => $t->format($x);
    $duzeltme = $invoice->adjustmentNotes->filter(fn ($n) => $n->status === \App\Enums\AdjustmentNoteStatus::Active)->sum('amount');
    $islemler = $invoice->transactions->sortBy('created_at');
    $basarili = $islemler->where('status', TS::Succeeded);
    $kredi = $basarili->filter(fn ($x) => $x->is_credit_transaction)->sum('amount');
    $defter = $pdf ? $basarili : $islemler;
    $durum = match ($invoice->status) {
        'paid' => ['Ödendi', '#16a34a', '#dcfce7'],
        'cancelled' => ['İptal', '#6b7280', '#f3f4f6'],
        'draft' => ['Taslak', '#6b7280', '#f3f4f6'],
        default => ['Ödenmedi', '#dc2626', '#fee2e2'],
    };
    $tarih = fn ($d) => $d ? $d->format('d/m/Y') : '—';
    $islemDurum = fn ($x) => match ($x->status) { TS::Succeeded => null, TS::Processing => 'İşleniyor', TS::Failed => 'Başarısız', default => null };
@endphp
<div class="fb" style="position: relative; color: #111827; font-family: 'DejaVu Sans', 'Segoe UI', Roboto, Arial, sans-serif; font-size: 12px; line-height: 1.45; background: #fff;">
    <style>
        .fb table { border-collapse: collapse; }
        .fb .fb-k td { padding: 0; vertical-align: top; }
        .fb .fb-h { font-weight: bold; font-size: 15px; margin: 0 0 4px; color: #111827; }
        .fb .fb-t { width: 100%; border: 1px solid #d1d5db; }
        .fb .fb-t th { background: #efefef; border: 1px solid #d1d5db; border-top: 2px solid {{ $vurgu }}; padding: 5px 8px; font-weight: bold; text-align: center; }
        .fb .fb-t td { border: 1px solid #d1d5db; padding: 5px 8px; vertical-align: top; }
        .fb .fb-t td.fb-s { text-align: right; font-weight: bold; background: #f5f5f5; }
        .fb .fb-t td.fb-c { text-align: center; }
        .fb .fb-t td.fb-b { text-align: center; font-weight: bold; white-space: nowrap; }
        .fb .fb-gri { color: #6b7280; }
    </style>

    {{-- durum şeridi (sağ üst köşe, kutunun dışına taşan kısmı kesilir) --}}
    @if ($a['fatura_damga'])
    <div style="position: absolute; top: {{ $pdf ? '-36px' : '-40px' }}; right: {{ $pdf ? '-42px' : '-44px' }}; width: 132px; height: 132px; overflow: hidden;">
        <div style="position: absolute; top: 28px; right: -64px; width: 230px; padding: 5px 0; text-align: center; background: {{ $durum[1] }}; color: #fff; font-size: 15px; font-weight: bold; letter-spacing: 3px; transform: rotate(45deg); opacity: .9;">{{ mb_strtoupper(str_replace('i', 'İ', $durum[0]), 'UTF-8') }}</div>
    </div>
    @endif

    {{-- logo + firma bilgisi --}}
    <table class="fb-k" style="width: 100%;">
        <tr>
            <td style="width: 50%; padding-top: 18px;">
                @if ($logo)
                <img src="{{ $logo }}" alt="{{ $a['fatura_marka'] }}" style="max-width: 260px; max-height: 90px;">
                @else
                <div style="color: {{ $renk }}; font-size: 30px; font-weight: bold; line-height: 1.05; letter-spacing: 1px;">{{ $a['fatura_marka'] }}</div>
                @endif
                @if ($a['fatura_slogan'])
                <div style="color: {{ $renk }}; font-size: 12px; margin-top: 4px;">{{ $a['fatura_slogan'] }}</div>
                @endif
            </td>
            <td style="width: 50%; text-align: right; padding-top: 84px;">
                @foreach ($saglayan as $i => $s)
                <div style="{{ $i === 0 ? 'font-size: 16px;' : '' }}">{{ $s }}</div>
                @endforeach
            </td>
        </tr>
    </table>

    {{-- başlık kutusu --}}
    <table class="fb-k" style="width: 100%; margin-top: 14px; background: #efefef;">
        <tr>
            <td style="padding: 10px 12px;">
                <div style="font-size: 20px; font-weight: bold; color: {{ $renk }};">
                    {{ $baslik }} No: {{ $no }}
                    @unless ($pdf)
                    <span style="display: inline-block; vertical-align: middle; margin-left: 8px; padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: bold; color: {{ $durum[1] }}; background: {{ $durum[2] }};">{{ $durum[0] }}</span>
                    @endunless
                </div>
                <div style="margin-top: 4px; font-size: 13px;">Fatura Tarihi: {{ $tarih($invoice->created_at) }}</div>
                @if ($invoice->due_at)
                <div style="font-size: 13px;">Son Ödeme Tarihi: {{ $tarih($invoice->due_at) }}</div>
                @endif
            </td>
        </tr>
    </table>

    {{-- fatura sahibi + ödeme bilgileri --}}
    <table class="fb-k" style="width: 100%; margin-top: 20px;">
        <tr>
            <td style="width: 50%; padding-right: 16px;">
                <p class="fb-h">Fatura Sahibi</p>
                @foreach ($alan as $s)
                <div>{{ $s }}</div>
                @endforeach
            </td>
            <td style="width: 50%;">
                @if ($odeme)
                <p class="fb-h">Ödeme Yapabileceğiniz Banka Bilgileri</p>
                @foreach ($odeme as $i => $s)
                <div @if($i === 0) style="font-weight: bold;" @endif>{{ $s }}</div>
                @endforeach
                @endif
            </td>
        </tr>
    </table>

    {{-- kalemler --}}
    <table class="fb-t" style="margin-top: 20px;">
        <thead>
            <tr><th>Açıklama</th><th style="width: 22%;">Toplam</th></tr>
        </thead>
        <tbody>
            @foreach ($invoice->items as $item)
            <tr>
                <td style="padding-bottom: 10px;">
                    {{ $item->description }}@if ($item->quantity > 1) (x{{ $item->quantity }})@endif{{ $vergi ? ' *' : '' }}
                    @if ($item->reference && $item->reference->label && $item->reference->label !== $item->description)
                    <br><span class="fb-gri" style="font-size: 11px;">{{ $item->reference->label }}</span>
                    @endif
                </td>
                <td class="fb-c" style="white-space: nowrap;">{{ $item->formattedTotal }}</td>
            </tr>
            @endforeach
            <tr><td class="fb-s">Ara Toplam</td><td class="fb-b">{{ $bicim($t->subtotal) }}</td></tr>
            @if ($vergi)
            <tr><td class="fb-s">%{{ +$invoice->tax->rate }} {{ $invoice->tax->name ?: 'KDV' }}</td><td class="fb-b">{{ $t->formatted->tax }}</td></tr>
            @endif
            @if ($duzeltme != 0)
            <tr><td class="fb-s">Düzeltmeler</td><td class="fb-b">{{ $bicim($duzeltme) }}</td></tr>
            @endif
            <tr><td class="fb-s">Kredi</td><td class="fb-b">{{ $bicim($kredi) }}</td></tr>
            <tr><td class="fb-s" style="border-top: 2px solid #9ca3af;">Toplam</td><td class="fb-b" style="border-top: 2px solid #9ca3af;">{{ $invoice->formattedTotal }}</td></tr>
        </tbody>
    </table>
    @if ($vergi)
    <div class="fb-gri" style="font-size: 11px; margin-top: 4px;">* Vergilendirilen bir kalemi gösterir.</div>
    @endif

    {{-- defter (ödemeler) --}}
    <p class="fb-h" style="margin-top: 20px;">Defter</p>
    <table class="fb-t">
        <thead>
            <tr><th style="width: 15%;">Tarih</th><th style="width: 30%;">Tür</th><th>Referans</th><th style="width: 22%;">Tutar</th></tr>
        </thead>
        <tbody>
            @forelse ($defter as $tr)
            <tr>
                <td class="fb-c">{{ $tarih($tr->created_at) }}</td>
                <td class="fb-c">
                    {{ $tr->is_credit_transaction ? 'Kredi' : ($tr->gateway?->name ?? 'Bakiye') }} — Ödeme
                    @if ($d = $islemDurum($tr))<br><span class="fb-gri" style="font-size: 11px;">{{ $d }}</span>@endif
                </td>
                <td class="fb-c" style="word-break: break-all;">{{ $tr->transaction_id ?: '—' }}</td>
                <td class="fb-c" style="white-space: nowrap;">
                    {{ $tr->formattedAmount }}
                    @if ($tr->refunded_amount > 0)<br><span class="fb-gri" style="font-size: 11px;">İade: {{ $tr->formattedRefundedAmount }}</span>@endif
                </td>
            </tr>
            @empty
            <tr><td colspan="4" style="padding: 8px;">İlişkili İşlem Bulunamadı</td></tr>
            @endforelse
            <tr><td colspan="3" class="fb-s">Bakiyeniz</td><td class="fb-b">{{ $bicim(max(0, (float) $invoice->remaining)) }}</td></tr>
        </tbody>
    </table>

    @if ($not || $imza || $a['fatura_imza_ad'])
    <table class="fb-k" style="width: 100%; margin-top: 22px;">
        <tr>
            <td style="width: 60%; vertical-align: bottom;">
                @if ($not)
                <div style="font-style: italic; font-size: 11px; color: #374151; max-width: 360px;">{{ $not }}</div>
                @endif
            </td>
            <td style="width: 40%; text-align: center; vertical-align: bottom;">
                @if ($imza)
                <img src="{{ $imza }}" alt="İmza" style="max-width: 190px; max-height: 110px;">
                @endif
                @if ($a['fatura_imza_ad'])
                <div style="color: {{ $renk }}; font-size: 14px; letter-spacing: 1px; margin-top: 2px;">{{ mb_strtoupper($a['fatura_imza_ad'], 'UTF-8') }}</div>
                @endif
            </td>
        </tr>
    </table>
    @endif

    @if ($pdf)
    <div style="text-align: center; font-size: 10px; margin-top: 18px;">PDF Oluşturuldu {{ now()->format('d/m/Y') }}</div>
    @endif
</div>
