extends Node3D

signal shield_hit
signal shield_missed
signal wave_blocked

var event_seq := 0
var last_event := ""
var events: Array[Dictionary] = []
var reduced_motion := false

func confirm(event: StringName, cell: Vector2i) -> void:
	event_seq += 1
	last_event = event
	events.append({"seq": event_seq, "event": event, "cell": [cell.x, cell.y]})
	if events.size() > 32:
		events.pop_front()
	emit_signal(event)

func clear_events() -> void:
	last_event = ""
	events.clear()
