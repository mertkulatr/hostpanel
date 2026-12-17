<div x-data="{ src: null, dl: null }" x-on:ekip-resim.window="src = $event.detail.src; dl = $event.detail.dl" x-on:keydown.escape.window="src = null">
    <template x-teleport="body">
        <div class="ek-lightbox" x-show="src" x-transition.opacity x-on:click.self="src = null" style="display:none">
            <a class="dl" :href="dl" title="İndir">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-download-2-line') }}</a>
            <button class="x" type="button" x-on:click="src = null" title="Kapat">{{ \Paymenter\Extensions\Others\Ekip\Ekip::ikon('ri-close-line') }}</button>
            <img :src="src" alt="">
        </div>
    </template>
</div>
