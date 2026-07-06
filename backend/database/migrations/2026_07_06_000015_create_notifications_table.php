<?php

use Illuminate\Database\Migrations\Migration;
use Illuminate\Database\Schema\Blueprint;
use Illuminate\Support\Facades\Schema;

return new class extends Migration
{
    /**
     * Single unified table backing each subscriber's dashboard notification center.
     * This is a bespoke table, not Laravel's built-in polymorphic notifications table --
     * both admin-composed announcements and automatic system notifications write here.
     */
    public function up(): void
    {
        Schema::create('notifications', function (Blueprint $table) {
            $table->id();
            $table->foreignId('subscriber_id')->constrained()->cascadeOnDelete();
            $table->enum('type', [
                'admin_announcement',
                'major_strategy_change',
                'account_suspended',
                'trial_ending_soon',
                'payment_failed',
            ]);
            $table->string('title');
            $table->text('body');
            $table->foreignId('source_announcement_id')->nullable()->constrained('announcements')->nullOnDelete();
            $table->timestamp('read_at')->nullable();
            $table->timestamp('created_at')->nullable();

            $table->index(['subscriber_id', 'read_at']);
        });
    }

    public function down(): void
    {
        Schema::dropIfExists('notifications');
    }
};
