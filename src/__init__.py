"""Mouse Rig V2 - Unified fluent API for mouse movement

This is the main entry point for the mouse rig system.

Example usage:
    from .src import rig

    def my_action():
        r = rig()
        r.speed.to(10)
        r.direction(1, 0)  # Start moving right

    def boost():
        r = rig()
        r.layer("boost").speed.add(10).hold(2000)

    def sprint():
        r = rig()
        r.layer("sprint").speed.mul(2).over(500).hold(3000).revert(500)
"""

from typing import Optional
import os
import threading
import time
from talon import actions, app

from .contracts import (
    VALID_RIG_METHODS,
    VALID_RIG_PROPERTIES
)
from .ui import show_reloading_notification

# Module-level references - set by _on_ready via _build_classes
# Contracts symbols (used in class method bodies, safe to be None at import time)
from . import contracts as _contracts_mod
from . import state as _state_mod
from . import builder as _builder_mod

_global_state = None
_global_state_lock = threading.Lock()
_ready = False


def _on_ready():
    """Initialize all modules by getting rig-core and calling _build_classes in order"""
    global _ready
    core = actions.user.rig_core()

    # Import all submodules
    from . import core as _core_mod
    from . import mode_operations as _mode_ops_mod
    from . import layer_group as _layer_group_mod

    # Call _build_classes in dependency order
    _core_mod._build_classes(core)
    _contracts_mod._build_classes(core)
    _mode_ops_mod._build_classes(core)
    _layer_group_mod._build_classes(core)
    _state_mod._build_classes(core)
    _builder_mod._build_classes(core)

    _ready = True


app.register("ready", _on_ready)


def _get_global_state():
    """Get or create the global rig state"""
    global _global_state
    with _global_state_lock:
        if _global_state is None:
            _global_state = _state_mod.RigState()
        return _global_state


def reload_rig():
    """Clear the rig state and touch all Python files to force Talon reload

    Manually triggers reload by:
    1. Stopping active movements and clearing state
    2. Touching all Python files in src/ and tests/ to trigger Talon's file watcher

    Call this manually when you want to reload code changes.
    """
    global _global_state

    if _global_state is not None:
        # Stop any active movements
        try:
            with _global_state._locked():
                # Stop movement first (sets base speed to 0)
                _global_state.stop(transition_ms=0)
                # Then stop the frame loop
                _global_state._stop_frame_loop()
        except Exception as e:
            pass
        _global_state = None

    # Show brief notification before reload
    show_reloading_notification()
    # Small delay to ensure notification is visible before reload
    time.sleep(0.1)

    # Touch all Python files in src/ and tests/ to trigger Talon's file watcher
    # Touch src/__init__.py FIRST so module reinitializes properly
    src_dir = os.path.dirname(__file__)
    parent_dir = os.path.dirname(src_dir)

    touched_count = 0

    # Touch src/__init__.py first (order matters for Talon's reload)
    init_file = os.path.join(src_dir, '__init__.py')
    if os.path.exists(init_file):
        try:
            os.utime(init_file, None)
            touched_count += 1
        except Exception as e:
            pass

    # Then touch other src/ files (skip ui.py so notification cron job can execute)
    for filename in os.listdir(src_dir):
        if filename.endswith('.py') and filename not in ('__init__.py', 'ui.py'):
            filepath = os.path.join(src_dir, filename)
            try:
                os.utime(filepath, None)
                touched_count += 1
            except Exception as e:
                pass

    # Then touch tests/ files
    tests_dir = os.path.join(parent_dir, 'tests')
    if os.path.exists(tests_dir):
        for filename in os.listdir(tests_dir):
            if filename.endswith('.py'):
                filepath = os.path.join(tests_dir, filename)
                try:
                    os.utime(filepath, None)
                    touched_count += 1
                except Exception as e:
                    pass


class StopHandle:
    """Handle returned by stop() that allows adding callbacks via .then()"""

    def __init__(self, state):
        self._state = state

    def then(self, callback):
        """Add a callback to be executed when the system fully stops

        The callback will only fire when:
        - The deceleration completes (if a transition time was specified)
        - The frame loop stops naturally
        - No other operations interrupt the stop

        Args:
            callback: Function to call when stopped
        """
        self._state.add_stop_callback(callback)
        return self


class ScrollStopHandle:
    """Handle returned by scroll.stop() that allows adding callbacks via .then()"""

    def __init__(self, state):
        self._state = state

    def then(self, callback):
        """Add a callback to be executed when scroll fully stops

        Args:
            callback: Function to call when scroll stopped
        """
        self._state.add_scroll_stop_callback(callback)
        return self


class MoveStopHandle:
    """Handle returned by move.stop() that allows adding callbacks via .then()"""

    def __init__(self, state):
        self._state = state

    def then(self, callback):
        """Add a callback to be executed when movement fully stops

        Args:
            callback: Function to call when movement stopped
        """
        self._state.add_move_stop_callback(callback)
        return self


class Rig:
    """Main entry point for mouse rig operations

    All property accesses and methods return RigBuilder for fluent chaining.
    """

    def __init__(self):
        self._state = _get_global_state()

    # ========================================================================
    # PROPERTY ACCESSORS (base layer)
    # ========================================================================

    @property
    def pos(self):
        """Position property accessor (base layer)"""
        return _builder_mod.RigBuilder(self._state).pos

    @property
    def speed(self):
        """Speed property accessor (base layer)"""
        return _builder_mod.RigBuilder(self._state).speed

    @property
    def direction(self):
        """Direction property accessor (base layer)"""
        return _builder_mod.RigBuilder(self._state).direction

    @property
    def vector(self):
        """Vector property accessor (base layer)"""
        return _builder_mod.RigBuilder(self._state).vector

    @property
    def scroll(self):
        """Scroll property accessor (base layer)"""
        return _builder_mod.RigBuilder(self._state).scroll

    @property
    def move(self):
        """Movement-only proxy - delegates to rig but with movement-only stop()"""
        return _MoveProxy(self._state)

    # ========================================================================
    # LAYER METHOD
    # ========================================================================

    def layer(self, name: str, order: Optional[int] = None):
        """Create a user layer

        Args:
            name: Layer name
            order: Optional execution order (lower numbers execute first)
        """
        return _builder_mod.RigBuilder(self._state, layer=name, order=order)

    def api(self, api: str):
        """Set API override for mouse operations

        Args:
            api: Mouse API to use ('talon', 'platform', 'windows_send_input', etc.)

        Returns:
            RigBuilder with API pre-configured

        Example:
            rig.api("talon").pos.by(100, 0)
        """
        return _builder_mod.RigBuilder(self._state).api(api)

    # ========================================================================
    # BEHAVIOR SUGAR (returns builder with behavior pre-set)
    # ========================================================================

    @property
    def stack(self):
        """Stack behavior accessor"""
        return _BehaviorAccessor(self._state, "stack")

    @property
    def replace(self):
        """Replace behavior accessor"""
        return _BehaviorAccessor(self._state, "replace")

    @property
    def queue(self):
        """Queue behavior accessor"""
        return _BehaviorAccessor(self._state, "queue")

    @property
    def throttle(self):
        """Throttle behavior accessor"""
        return _BehaviorAccessor(self._state, "throttle")

    @property
    def debounce(self):
        """Debounce behavior accessor"""
        return _BehaviorAccessor(self._state, "debounce")

    # ========================================================================
    # SPECIAL OPERATIONS
    # ========================================================================

    def stop(self, ms: Optional[float] = None, easing: str = "linear") -> StopHandle:
        """Stop everything: bake all layers, clear builders, decelerate to 0

        Args:
            ms: Optional duration to decelerate over. If None, stops immediately.
            easing: Easing function for gradual deceleration

        Returns:
            StopHandle: Handle that allows chaining .then(callback) to execute
                       when the system fully stops
        """
        ms = _contracts_mod.validate_timing(ms, 'ms', method='stop')
        self._state.stop(ms, easing)
        return StopHandle(self._state)

    def reset(self):
        """Reset everything to default state

        Clears all layers, resets base speed to 0, base direction to (1, 0),
        and clears all tracking. Useful when properties persist unexpectedly.

        Example:
            rig.reset()  # Clean slate
        """
        self._state.reset()

    def reverse(self, ms: Optional[float] = None, easing: str = "linear"):
        """Reverse direction of all movement (base + layers)

        Args:
            ms: Optional transition duration. If None, reverses instantly.
                If provided, creates smooth transition through zero.
            easing: Easing function for gradual reversal

        Examples:
            rig.reverse()         # Instant 180° turn
            rig.reverse(1000)     # Smooth turn over 1 second
        """
        ms = _contracts_mod.validate_timing(ms, 'ms', method='reverse') if ms is not None else None

        with self._state._locked():
            if ms is not None:
                # Gradual reverse: emit copies to bridge transition
                self._emit_reverse_copies(ms, easing)

            # Always reverse all directions (instant or gradual)
            self._reverse_all_directions()

    def _emit_reverse_copies(self, ms: float, easing: str = "linear"):
        """Helper: Emit copies of all layers and base velocity for gradual reverse transitions

        Copies each layer twice to provide 2x contribution that fades out,
        which bridges from current velocity to reversed velocity smoothly.

        Special handling for base layers:
        - Base layers use override semantics (directly set base values)
        - Can't be copied/emitted like offset layers
        - Instead, calculate their velocity contribution and emit as vector offset
        """
        emitted_base_layer = False

        for layer_name in list(self._state._layer_groups.keys()):
            group = self._state._layer_groups[layer_name]

            # Special handling for base layers
            if group.is_base:
                # Base layers with add/by operators are semantically additive
                # (even though stored as override), so we can emit their contribution
                if group.builders and group.builders[0].config.operator in ("by", "add"):
                    # Get the CURRENT animated contribution from the layer
                    current_value = group.get_current_value()
                    base_value = self._state._base_speed if layer_name == "base.speed" else 0

                    # Calculate current contribution (how much it's adding right now)
                    contribution = current_value - base_value

                    # Emit as vector offset (2x copies like other layers)
                    try:
                        current_direction = self._state._base_direction
                        offset_vec = current_direction * contribution

                        # Create 2 emit layers with the contribution
                        for i in range(2):
                            emit_name = f"emit.copy.{layer_name}.{int(time.perf_counter() * 1000000)}"
                            self.layer(emit_name).vector.offset.to(offset_vec.x, offset_vec.y).revert(ms, easing)
                            if emit_name in self._state._layer_groups:
                                self._state._layer_groups[emit_name].is_emit_layer = True

                        emitted_base_layer = True
                    except Exception as e:
                        pass
                continue

            try:
                # Intentional - 2 copies for non-base layers
                self.layer(layer_name).copy().emit(ms, easing)
                self.layer(layer_name).copy().emit(ms, easing)
            except Exception as e:
                pass

        # Create 2x base velocity as decaying offset
        # Skip if we already emitted base layer contributions (to avoid double-counting)
        if not emitted_base_layer:
            current_base_velocity = self._state._base_direction * self._state._base_speed
            offset_velocity = current_base_velocity * 2

            # Only create base emit layer if there's actual velocity to emit
            if abs(offset_velocity.x) > 0.001 or abs(offset_velocity.y) > 0.001:
                layer_name = f"emit.base.{int(time.perf_counter() * 1000000)}"
                self.layer(layer_name).vector.offset.to(offset_velocity.x, offset_velocity.y).revert(ms, easing)

                # Mark as emit layer so it won't be reversed
                if layer_name in self._state._layer_groups:
                    self._state._layer_groups[layer_name].is_emit_layer = True

    def _reverse_all_directions(self):
        """Helper: Reverse base direction, all layer accumulated values, and active builders

        Only reverses user-named layers, not emit layers (which should fade in their original direction).
        """
        with self._state._locked():
            # Core handles layer groups (direction/vector property_kind, skip emit layers)
            self._state.reverse_all_directions()

            # Mouse-specific: flip base direction fields
            self._state._base_direction = self._state._base_direction * -1

    def bake(self):
        """Bake all active builders to base state"""
        self._state.bake_all()

    def emit(self, ms: float = 1000, easing: str = "linear"):
        """Convert current total velocity to autonomous decaying offset

        Args:
            ms: Fade duration (default: 1000ms)
            easing: Easing function for the decay (default: "linear")

        Example:
            rig.emit(500, "ease_out").then(lambda: print("Momentum faded"))
        """
        with self._state._locked():
            # Get total current velocity (includes all layers)
            speed, direction = self._state._compute_velocity()
            current_velocity = direction * speed

            # Bake everything and zero out base speed
            self._state.bake_all()
            self._state._base_speed = 0.0

        layer_name = f"emit.base.{int(time.perf_counter() * 1000000)}"
        return self.layer(layer_name).vector.offset.to(current_velocity.x, current_velocity.y).revert(ms, easing)

    # ========================================================================
    # STATE ACCESS
    # ========================================================================

    @property
    def state(self):
        """Access to current computed state"""
        return self._state

    @property
    def base(self):
        """Access to base (baked) state"""
        return self._state.base

    def __getattr__(self, name: str):
        """Handle unknown attributes with helpful error messages"""
        # Combine all valid options
        all_valid = VALID_RIG_METHODS + VALID_RIG_PROPERTIES

        # Find closest match
        suggestion = _contracts_mod.find_closest_match(name, all_valid)

        msg = f"Rig has no attribute '{name}'"
        if suggestion:
            msg += f"\n\nDid you mean: '{suggestion}'?"
        else:
            msg += f"\n\nAvailable properties: {', '.join(VALID_RIG_PROPERTIES)}"
            msg += f"\nAvailable methods: {', '.join(VALID_RIG_METHODS)}"

        raise _contracts_mod.RigAttributeError(msg)


class _MoveProxy:
    """Proxy that delegates to Rig but provides movement-only stop()

    Blocks access to .scroll and .move (no rig.move.move).
    All other attribute access delegates to a fresh Rig instance.
    """

    def __init__(self, state):
        self._state = state

    def stop(self, ms: Optional[float] = None, easing: str = "linear") -> MoveStopHandle:
        """Stop movement only: bake movement layers, clear movement effects, decelerate to 0

        Leaves scroll layers and scroll speed untouched.

        Args:
            ms: Optional duration to decelerate over. If None, stops immediately.
            easing: Easing function for gradual deceleration

        Returns:
            MoveStopHandle: Handle that allows chaining .then(callback)
        """
        ms = _contracts_mod.validate_timing(ms, 'ms', method='stop')
        self._state.move_stop(ms, easing)
        return MoveStopHandle(self._state)

    _BLOCKED_ATTRS = {
        "scroll": "Cannot access 'scroll' through rig.move\n\n"
                  "rig.move is a movement-only namespace. Use rig.scroll instead.",
        "move": "Cannot access 'move' through rig.move\n\n"
                "rig.move is already the movement namespace.",
        "reset": "Cannot call reset() through rig.move\n\n"
                 "reset() clears all state including scroll. Use rig.reset() instead.",
        "state": "Cannot access 'state' through rig.move\n\n"
                 "state exposes both movement and scroll. Use rig.state instead.",
        "base": "Cannot access 'base' through rig.move\n\n"
                "base exposes both movement and scroll. Use rig.base instead.",
    }

    def __getattr__(self, name: str):
        if name in self._BLOCKED_ATTRS:
            raise _contracts_mod.RigAttributeError(self._BLOCKED_ATTRS[name])
        # Delegate to a Rig instance sharing the same state
        rig_inst = Rig.__new__(Rig)
        rig_inst._state = self._state
        return getattr(rig_inst, name)


class _BehaviorAccessor:
    """Helper to allow behavior to be used as property or method"""

    def __init__(self, state, behavior: str):
        self._state = state
        self._behavior = behavior

    def __call__(self, *args):
        """Called when used as method: rig.stack(3)"""
        builder = _builder_mod.RigBuilder(self._state)
        builder.config.behavior = self._behavior
        builder.config.behavior_args = args
        return builder

    @property
    def pos(self):
        """Property access: rig.stack.pos"""
        builder = _builder_mod.RigBuilder(self._state)
        builder.config.behavior = self._behavior
        return builder.pos

    @property
    def speed(self):
        """Property access: rig.stack.speed"""
        builder = _builder_mod.RigBuilder(self._state)
        builder.config.behavior = self._behavior
        return builder.speed

    @property
    def direction(self):
        """Property access: rig.stack.direction"""
        builder = _builder_mod.RigBuilder(self._state)
        builder.config.behavior = self._behavior
        return builder.direction


# Main entry point function
def rig() -> Rig:
    """Get a new Rig instance

    Returns:
        Rig instance for fluent API calls

    Example:
        rig = actions.user.mouse_rig()
        rig.speed.to(10)
        rig.direction(1, 0)
    """
    return Rig()

# Export public API
__all__ = ['rig', 'Rig', 'reload_rig', 'MoveStopHandle', 'StopHandle', 'ScrollStopHandle']
