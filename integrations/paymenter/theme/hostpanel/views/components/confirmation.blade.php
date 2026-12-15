@php
    $hpOnay = [
        'genel' => filled(theme('onay_genel_metni')) ? theme('onay_genel_metni')
            : 'Onayladığınızda bu işlem hesabınız adına hemen uygulanır. Bazı işlemler geri alınamaz; devam etmeden önce bilgileri kontrol edin.',
        'iptal' => filled(theme('onay_iptal_metni')) ? theme('onay_iptal_metni')
            : "Hizmet kapatıldığında bu hizmete ait web siteleri, dosyalar, veritabanları, e-posta hesapları ve içindeki tüm iletiler, DNS kayıtları ve ayarlar sunucularımızdan kalıcı olarak silinir. Silinen veriler hiçbir şekilde geri getirilemez.\n\nVerilerinizin yedeğini iptalden önce almak sizin sorumluluğunuzdadır; sizin aldığınız yedekler dışında verilerin geri yüklenmesi mümkün değildir.\n\n\"Hemen iptal et\" seçildiğinde hizmet derhal durdurulur. \"Dönem sonunda iptal et\" seçildiğinde hizmet, ödenmiş dönemin sonuna kadar kullanılabilir ve o tarihte kapatılır. Kullanılmayan süreye ait ücret iadesi hizmet sözleşmesi ve ilgili mevzuat hükümlerine tabidir.\n\nFatura ve ödeme kayıtları gibi yasal olarak saklanması gereken bilgiler, 6698 sayılı Kişisel Verilerin Korunması Kanunu ve ilgili mevzuatta öngörülen süreler boyunca saklanır.",
        'kutu' => filled(theme('onay_iptal_kutu')) ? theme('onay_iptal_kutu')
            : 'Yukarıdaki bilgilendirmeyi okudum; hizmete ait tüm verilerin kalıcı olarak silineceğini ve geri getirilemeyeceğini kabul ediyorum.',
    ];
@endphp
<div x-data x-init="
    window.hpOnayMetin = @js($hpOnay);
    const s = $store.confirmation;
    if (!s._hp) {
        const ilk = s.confirm.bind(s);
        Object.assign(s, { _hp: true, legal: '', check: '', checked: false, tone: '' });
        s.confirm = function (o) {
            ilk(o);
            this.title = o.title || 'Onay';
            this.legal = o.legal === false ? '' : (o.legal || window.hpOnayMetin.genel);
            this.check = o.check || '';
            this.checked = false;
            this.tone = o.tone || '';
            this.confirmText = (!o.confirmText || o.confirmText === 'Confirm') ? 'Onayla' : o.confirmText;
            this.cancelText = (!o.cancelText || o.cancelText === 'Cancel') ? 'Vazgeç' : o.cancelText;
        };
    }
"></div>
<template x-teleport="body">
    <div class="fixed inset-0 z-[70] flex items-center justify-center overflow-hidden bg-black/60 backdrop-blur-sm"
        x-show="$store.confirmation.show" x-cloak
        x-on:keydown.escape.window="!$store.confirmation.loading && $store.confirmation.close()">
        <div class="w-full mx-3 md:mx-auto text-left bg-background-secondary border border-neutral rounded-xl shadow-2xl max-h-[92vh] overflow-y-auto max-w-2xl"
            role="alertdialog" aria-modal="true"
            x-transition:enter="transition ease-out duration-200" x-transition:enter-start="opacity-0 scale-95"
            x-transition:enter-end="opacity-100 scale-100">
            <div class="flex items-start gap-4 px-6 pt-6">
                <div class="flex size-11 shrink-0 items-center justify-center rounded-full"
                    :class="$store.confirmation.tone === 'danger' ? 'bg-red-500/15 text-red-500' : 'bg-primary/15 text-primary'">
                    <x-ri-error-warning-line class="size-6" />
                </div>
                <div class="grow">
                    <h2 class="text-xl font-semibold text-base" x-text="$store.confirmation.title"></h2>
                    <p class="mt-1 text-base/90" x-text="$store.confirmation.message"></p>
                </div>
                <button type="button" @click="!$store.confirmation.loading && $store.confirmation.close()"
                    class="text-base/60 hover:text-base" aria-label="Kapat"
                    :class="{ 'opacity-50 cursor-not-allowed': $store.confirmation.loading }">
                    <x-ri-close-fill class="size-6" />
                </button>
            </div>

            <template x-if="$store.confirmation.legal">
                <div class="mx-6 mt-5 rounded-lg border p-4 text-sm leading-relaxed max-h-64 overflow-y-auto"
                    :class="$store.confirmation.tone === 'danger' ? 'border-red-500/40 bg-red-500/5' : 'border-neutral bg-background'">
                    <div class="mb-2 text-xs font-semibold uppercase tracking-wide"
                        :class="$store.confirmation.tone === 'danger' ? 'text-red-500' : 'text-muted'">Bilgilendirme</div>
                    <div class="text-base/80 whitespace-pre-line" x-text="$store.confirmation.legal"></div>
                </div>
            </template>

            <template x-if="$store.confirmation.check">
                <label class="mx-6 mt-4 flex cursor-pointer items-start gap-3 text-sm">
                    <input type="checkbox" class="mt-0.5 size-4 shrink-0 rounded accent-red-600"
                        x-model="$store.confirmation.checked">
                    <span x-text="$store.confirmation.check"></span>
                </label>
            </template>

            <div class="mt-6 flex flex-col-reverse gap-2 border-t border-neutral px-6 py-4 sm:flex-row sm:justify-end">
                <button type="button"
                    class="rounded-lg border border-neutral px-4 py-2 font-medium text-base hover:bg-neutral/40 disabled:opacity-50"
                    x-text="$store.confirmation.cancelText"
                    x-on:click="!$store.confirmation.loading && $store.confirmation.close()"
                    :disabled="$store.confirmation.loading"></button>
                <button type="button"
                    class="flex items-center justify-center gap-2 rounded-lg px-4 py-2 font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50"
                    :class="$store.confirmation.tone === 'danger' ? 'bg-red-600 hover:bg-red-700' : 'bg-primary hover:opacity-90'"
                    x-on:click="$store.confirmation.execute()"
                    :disabled="!!($store.confirmation.loading || ($store.confirmation.check && !$store.confirmation.checked))">
                    <template x-if="$store.confirmation.loading">
                        <x-ri-loader-5-fill class="size-4 animate-spin" />
                    </template>
                    <span x-text="$store.confirmation.loading ? 'İşleniyor...' : $store.confirmation.confirmText"></span>
                </button>
            </div>
        </div>
    </div>
</template>
<script>
    // wire:confirm tarayıcının "Are you sure?" penceresini açar; onun yerine bu sayfa içi pencere kullanılır.
    (() => {
        if (window.__hpOnayKanca) return;
        window.__hpOnayKanca = true;
        const yerel = window.confirm.bind(window);
        let gecis = false;
        window.confirm = (m) => { if (gecis) { gecis = false; return true; } return yerel(m); };
        document.addEventListener('click', (e) => {
            const el = e.target.closest && e.target.closest('[wire\\:confirm]');
            if (!el || gecis || !window.Alpine || !Alpine.store('confirmation')) return;
            e.preventDefault();
            e.stopImmediatePropagation();
            const m = el.getAttribute('wire:confirm');
            Alpine.store('confirmation').confirm({
                title: 'İşlemi onaylayın',
                message: (!m || m === 'Are you sure?') ? 'Bu işlemi yapmak istediğinizden emin misiniz?' : m,
                callback: () => { gecis = true; el.click(); gecis = false; },
            });
        }, true);
    })();
</script>
