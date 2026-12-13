<div class="box">
  <span class="badge">● Yalnızca yöneticiler</span>
  <h2>Yönetici girişi</h2>
  <p class="sub">Devam etmek için yönetici hesabınla giriş yap.</p>
  <form wire:submit="submit">
    <div class="f"><label for="em">E-posta</label>
      <input id="em" type="email" wire:model="email" autocomplete="username" required autofocus>
      @error('email')<div class="err">{{ $message }}</div>@enderror</div>
    <div class="f"><label for="pw">Şifre</label>
      <input id="pw" type="password" wire:model="password" autocomplete="current-password" required>
      @error('password')<div class="err">{{ $message }}</div>@enderror</div>
    <div class="row"><label><input type="checkbox" wire:model="remember"> Beni hatırla</label>
      <a href="{{ route('password.request') }}">Şifremi unuttum</a></div>
    @if (config('settings.captcha') && config('settings.captcha') !== 'disabled')
      <div class="f"><x-captcha :form="'login'" />@error('captcha')<div class="err">{{ $message }}</div>@enderror</div>
    @endif
    <button type="submit" wire:loading.attr="disabled"><span wire:loading.remove>Giriş yap</span><span wire:loading>Kontrol ediliyor…</span></button>
  </form>
  <div class="foot"><a href="{{ url('/') }}">← Siteye dön</a></div>
</div>
