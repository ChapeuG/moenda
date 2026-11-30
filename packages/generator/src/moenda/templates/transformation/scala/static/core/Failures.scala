package pipeline.core

import java.io.{PrintWriter, StringWriter}

/** Classifica a falha de um job para quem opera saber se vale tentar de novo e o que olhar primeiro. */
object Failures {

  final case class Kind(code: String, retry: Boolean, hint: String)

  val Access = Kind("ACESSO", false, "Permissão negada: confira a role do job, a política do bucket e o segredo.")
  val Network = Kind("REDE", true, "Falha de conexão ou tempo esgotado: tente de novo; se repetir, veja rede e endpoint.")
  val Missing = Kind("NAO_ENCONTRADO", false, "Caminho, tabela ou coluna não existe: confira os argumentos e o catálogo.")
  val Schema = Kind("ESQUEMA", false, "Coluna ou tipo diferente do esperado: compare a origem com a definição da tabela.")
  val Capacity = Kind("CAPACIDADE", true, "Memória ou disco insuficiente: aumente o cluster ou reduza o volume da carga.")
  val Code = Kind("CODIGO", false, "Erro no código do job: veja o stack trace.")
  val Unknown = Kind("DESCONHECIDO", false, "Falha sem classificação: veja o stack trace completo.")

  /** (trecho procurado no nome da exceção ou na mensagem, em minúsculas) -> tipo. A primeira regra que bater vence. */
  val Rules: Seq[(Seq[String], Kind)] = Seq(
    Seq("accessdenied", "access denied", "forbidden", "403", "not authorized", "unauthorized") -> Access,
    Seq("outofmemory", "out of memory", "no space left", "container killed", "exceeding memory") -> Capacity,
    Seq("timeout", "timed out", "connection refused", "connection reset", "unknownhost", "throttl", "slowdown") -> Network,
    Seq("filenotfound", "path does not exist", "nosuchkey", "table or view not found", "nosuchtable",
      "table_or_view_not_found") -> Missing,
    Seq("analysisexception", "cannot resolve", "unresolved_column", "datatype mismatch", "schema mismatch",
      "cannot cast") -> Schema,
    Seq("nullpointerexception", "classcastexception", "matcherror", "nosuchelementexception",
      "illegalargumentexception", "indexoutofbounds") -> Code
  )

  final case class Failure(kind: Kind, error: Throwable, detail: String) {
    def asMessage(context: Map[String, String]): Map[String, String] =
      Map("tipo" -> kind.code, "tentar_de_novo" -> kind.retry.toString, "o_que_olhar" -> kind.hint,
        "erro" -> s"${error.getClass.getSimpleName}: ${error.getMessage}") ++ context.map { case (k, v) => s"contexto.$k" -> v }
  }

  private def chain(error: Throwable): Seq[Throwable] =
    Iterator.iterate(error)(_.getCause).takeWhile(_ != null).take(20).toSeq

  private def stackTrace(error: Throwable): String = {
    val out = new StringWriter()
    error.printStackTrace(new PrintWriter(out))
    out.toString.takeRight(4000)
  }

  /** Percorre a exceção e as causas dela e aplica a primeira regra que bater. */
  def classify(error: Throwable): Failure = {
    val texts = chain(error).map(e => s"${e.getClass.getName} ${Option(e.getMessage).getOrElse("")}".toLowerCase)
    val kind = Rules.collectFirst { case (needles, k) if texts.exists(t => needles.exists(t.contains)) => k }
    Failure(kind.getOrElse(Unknown), error, stackTrace(error))
  }

  /** Roda work e devolve a falha classificada (ou None se deu certo). */
  def guarded(work: => Unit): Option[Failure] =
    try { work; None } catch { case scala.util.control.NonFatal(e) => Some(classify(e)) }
}
