;; The initial view is blank. Account controls require explicit configuration.
(module
  (import "app" "mount" (func $mount (param i32)))
  (func (export "start") (param $configured i32)
    local.get $configured
    call $mount))
