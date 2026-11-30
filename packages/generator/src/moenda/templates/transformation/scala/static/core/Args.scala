package pipeline.core

/** Leitura dos argumentos do job (--nome valor, em qualquer ordem). */
object Args {
  val Required: Seq[String] = Seq("table_name", "data_source", "output_uri")

  def read(argv: Array[String]): Map[String, String] =
    argv.toSeq.sliding(2, 1).collect {
      case Seq(key, value) if key.startsWith("--") && !value.startsWith("--") => key.drop(2) -> value
    }.toMap

  def require(params: Map[String, String], names: Seq[String] = Required): Unit = {
    val missing = names.filterNot(n => params.get(n).exists(_.nonEmpty))
    if (missing.nonEmpty)
      throw new IllegalArgumentException("Argumentos obrigatórios ausentes: " + missing.map("--" + _).mkString(", "))
  }
}
