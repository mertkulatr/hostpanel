{{-- Yönetim paneli: düzenli yazı tipi ve düğmeler (Türkçe yönetim eklentisi) --}}
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
    :root { --hp-radius: .625rem; }
    html, body, .fi-body, .fi-body * { font-family: 'Inter', ui-sans-serif, system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif; }
    .fi-body { -webkit-font-smoothing: antialiased; letter-spacing: -.005em; }
    /* düğmeler: aynı yükseklik, yuvarlaklık ve kalınlık */
    .fi-btn { border-radius: var(--hp-radius) !important; font-weight: 600 !important; min-height: 2.25rem; gap: .4rem; }
    .fi-btn.fi-size-sm, .fi-btn.fi-size-xs { min-height: 2rem; }
    .fi-icon-btn { border-radius: var(--hp-radius) !important; }
    .fi-ac-btn-group, .fi-ac { gap: .5rem; }
    /* başlıklar ve kartlar */
    .fi-header-heading { font-weight: 700 !important; letter-spacing: -.02em; }
    .fi-section, .fi-ta-ctn, .fi-wi-stats-overview-stat, .fi-fo-builder-item { border-radius: .875rem !important; }
    .fi-section-header-heading { font-weight: 600 !important; }
    /* tablolar */
    .fi-ta-header-cell { font-size: .72rem !important; text-transform: uppercase; letter-spacing: .05em; font-weight: 600 !important; }
    .fi-ta-cell { font-size: .875rem; }
    .fi-badge { border-radius: 999px !important; font-weight: 600 !important; }
    /* form alanları */
    .fi-input-wrp, .fi-select-input, .fi-fo-field-wrp input { border-radius: var(--hp-radius) !important; }
    .fi-fo-field-label-content { font-weight: 600 !important; }
    /* menü */
    .fi-sidebar-item-label { font-weight: 500; }
    .fi-sidebar-group-label { font-size: .7rem !important; text-transform: uppercase; letter-spacing: .08em; }
</style>
