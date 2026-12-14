<div class="bg-primary-800 p-4 sm:p-6 rounded-lg mt-2">
    <h1 class="text-2xl font-semibold mb-3">{{ __('ticket.create_ticket') }}</h1>

    @if ($errors->any())
        <div class="mb-4 rounded-lg border border-red-500/60 bg-red-500/10 p-3 text-sm" role="alert"
            x-data x-init="$nextTick(() => $el.scrollIntoView({ block: 'center', behavior: 'smooth' }))">
            <p class="font-semibold text-red-500">Lütfen işaretli alanları kontrol edin:</p>
            <ul class="mt-1 list-disc pl-5 text-red-400">
                @foreach (array_unique($errors->all()) as $hata)
                    <li>{{ $hata }}</li>
                @endforeach
            </ul>
        </div>
    @endif

    <div class="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <x-form.input wire:model="subject" label="{{ __('ticket.subject') }}" name="subject" required
            class="{{ $errors->has('subject') ? '!border-red-500' : '' }}" />
        @if (count($departments) > 0)
            <x-form.select wire:model="department" label="{{ __('ticket.department') }}" name="department" required
                class="{{ $errors->has('department') ? '!border-red-500' : '' }}">
                <option value="">{{ __('ticket.select_department') }}</option>
                @foreach ($departments as $department)
                    <option value="{{ $department }}">{{ $department }}</option>
                @endforeach
            </x-form.select>
        @endif
        <x-form.select wire:model="priority" label="{{ __('ticket.priority') }}" name="priority" required
            class="{{ $errors->has('priority') ? '!border-red-500' : '' }}">
            <option value="">{{ __('ticket.select_priority') }}</option>
            <option value="low">{{ __('ticket.low') }}</option>
            <option value="medium">{{ __('ticket.medium') }}</option>
            <option value="high">{{ __('ticket.high') }}</option>
        </x-form.select>
        <x-form.select wire:model="service" label="{{ __('ticket.service') }}" name="service">
            <option value="">{{ __('ticket.select_service') }}</option>
            @foreach ($services as $product)
                <option value="{{ $product->id }}">{{ $product->product->name }} ({{ $product->label }}) ({{ __('services.statuses.' . $product->status) }})
                    @if ($product->expires_at)
                        - {{ $product->expires_at->translatedFormat('d M Y') }}
                    @endif
                </option>
            @endforeach
        </x-form.select>
        <div class="sm:col-span-2">
            <form wire:submit.prevent="create" novalidate>
                <label for="editor" class="block text-sm font-medium text-primary-100 mb-1">
                    {{ __('ticket.initial_message') }} <span class="text-red-500">*</span>
                </label>
                <div wire:ignore class="rounded-md {{ $errors->has('message') ? 'ring-2 ring-red-500' : '' }}">
                    <textarea id="editor" placeholder="{{ __('ticket.initial_message') }}"></textarea>
                </div>
                @error('message')
                    <p class="text-sm text-red-500 mt-1">{{ $message }}</p>
                @enderror

                <x-ek-yukle />

                <div class="mt-3 flex justify-end">
                    <x-button.primary class="sm:!w-fit" type="submit" wire:target="create,attachments" wire:loading.attr="disabled">
                        {{ __('ticket.create') }}
                    </x-button.primary>
                </div>
            </form>
            <x-easymde-editor />
        </div>
    </div>
</div>
