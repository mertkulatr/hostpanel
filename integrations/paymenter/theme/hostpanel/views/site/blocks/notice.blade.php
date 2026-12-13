@php
    $c = ['info' => 'border-info/30 bg-info/10 text-info', 'success' => 'border-success/30 bg-success/10 text-success',
          'warning' => 'border-warning/30 bg-warning/10 text-warning', 'danger' => 'border-error/30 bg-error/10 text-error'][$d['style'] ?? 'info'] ?? 'border-info/30 bg-info/10 text-info';
    $ic = ['success' => 'ri-checkbox-circle-line', 'warning' => 'ri-error-warning-line', 'danger' => 'ri-alarm-warning-line'][$d['style'] ?? 'info'] ?? 'ri-information-line';
@endphp
<div class="{{ $compact ? 'mb-6' : 'container my-6' }}">
    <div class="flex items-start gap-3 rounded-xl border px-5 py-4 {{ $c }}">
        <x-dynamic-component :component="$ic" class="mt-0.5 size-5 shrink-0" />
        <div class="flex-1 text-sm font-medium text-base">{{ $d['text'] ?? '' }}</div>
        @if (!empty($d['link_text']) && !empty($d['link_url']))
        <a href="{{ $d['link_url'] }}" class="shrink-0 text-sm font-semibold underline">{{ $d['link_text'] }}</a>
        @endif
    </div>
</div>
